"""
Recuperação de arquivos do Nomad que estão FALTANDO.

De onde vem o que é esperado:
- do pacote OFICIAL (assinado): o código (nomad/, iniciar_nomad.bat...) e a lista
  de arquivos grandes (motor/ e modelo/) com o SHA-256 de cada um;
- do manifesto do próprio HD: o hash de cada arquivo que sumiu.

De onde vem o conteúdo:
- código: de dentro do pacote oficial;
- motor e modelos: da lista oficial de downloads (nomad/downloads.json, assinada com o
  código), quando o SHA-256 esperado é o da lista; senão, dos arquivos da mesma Release
  oficial no GitHub, pelo nome do arquivo.

Regra de segurança: nada é colocado no HD sem antes conferir tamanho e SHA-256
com um valor confiável (assinatura oficial ou manifesto). Arquivo que não
confere é descartado. Nada é executado.
"""
from __future__ import annotations

import hashlib
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from . import atualizacao, baixador
from .idioma import T

FOLGA_DE_ESPACO = 200 * 1024 * 1024


@dataclass(frozen=True)
class Esperado:
    caminho: str            # relativo à raiz, com "/"
    tamanho: int
    sha256: str


@dataclass
class Resultado:
    recuperados: list[str] = field(default_factory=list)
    falhas: list[tuple[str, str]] = field(default_factory=list)     # (caminho, motivo)


def esperados_do_pacote(conteudo: atualizacao.Conteudo | None, extras: Iterable[atualizacao.Extra],
                        incluir_codigo: bool = True) -> list[Esperado]:
    saida: list[Esperado] = []
    if conteudo is not None and incluir_codigo:
        for rel, dados in conteudo.arquivos.items():
            saida.append(Esperado(rel, len(dados), hashlib.sha256(dados).hexdigest()))
    saida += [Esperado(e.caminho, e.tamanho, e.sha256) for e in extras]
    return saida


def esperados_do_manifesto(manifesto, caminhos: Iterable[str]) -> list[Esperado]:
    saida = []
    for rel in caminhos:
        e = manifesto.arquivos.get(rel.casefold())
        if e is not None:
            saida.append(Esperado(e.caminho, e.tamanho, e.sha256))
    return saida


def _recuperavel(rel: str) -> bool:
    topo = rel.split("/", 1)[0].casefold()
    return (rel in atualizacao.ARQUIVOS_RAIZ or topo == atualizacao.PASTA_CODIGO
            or topo in atualizacao.PASTAS_EXTRAS)


def faltando(raiz: Path, esperados: Iterable[Esperado]) -> list[Esperado]:
    """Os esperados que não existem no HD (sem repetir caminhos)."""
    vistos: set[str] = set()
    saida = []
    for e in esperados:
        chave = e.caminho.casefold()
        if chave in vistos or e.caminho in atualizacao.IGNORADOS:
            continue
        vistos.add(chave)
        p = Path(raiz) / e.caminho
        if not p.is_file() and not p.is_symlink():
            saida.append(e)
    return sorted(saida, key=lambda x: x.caminho.casefold())


def tamanho_legivel(n: int) -> str:
    for unidade, fator in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= fator:
            return f"{n / fator:.1f} {unidade}".replace(".", ",")
    return f"{n} B"


def _item_da_lista(raiz: Path, e: Esperado):
    """O item da lista oficial de downloads com o mesmo destino e o mesmo SHA-256 (ou None)."""
    try:
        lista = baixador.carregar_lista(raiz)
    except baixador.ErroDownload:
        return None
    for item in lista.values():
        if item.destino.casefold() == e.caminho.casefold() and item.sha256 == e.sha256 and item.tamanho == e.tamanho:
            return item
    return None


def recuperar(raiz: Path, faltas: Iterable[Esperado], conteudo: atualizacao.Conteudo | None,
              itens_pasta: list[atualizacao.ItemRelease] | None,
              escrever: Callable[[str, str | None], None],
              barra: Callable[[str], object] | None = None,
              baixar: Callable[..., None] | None = None) -> Resultado:
    """Coloca no HD os arquivos que faltam, sempre conferidos. Nunca lança erro: devolve o que deu certo."""
    raiz = Path(raiz)
    baixar = baixar or atualizacao.baixar_para_arquivo
    codigo = {r.casefold(): d for r, d in (conteudo.arquivos.items() if conteudo else ())}
    r = Resultado()
    for e in faltas:
        destino = raiz / e.caminho
        if not _recuperavel(e.caminho):
            r.falhas.append((e.caminho, T("fora das pastas que o Nomad sabe recuperar",
                                          "outside the folders Nomad can recover")))
            continue
        try:
            dados = codigo.get(e.caminho.casefold())
            if dados is not None:
                if len(dados) != e.tamanho or hashlib.sha256(dados).hexdigest() != e.sha256:
                    r.falhas.append((e.caminho, T("a versão oficial tem outro conteúdo para este arquivo",
                                                  "the official version has different content for this file")))
                    continue
                destino.parent.mkdir(parents=True, exist_ok=True)
                temporario = destino.with_name(destino.name + ".nomad_tmp")
                temporario.write_bytes(dados)
                os.replace(temporario, destino)
                r.recuperados.append(e.caminho)
                continue
            if e.caminho.split("/", 1)[0].casefold() not in atualizacao.PASTAS_EXTRAS:
                r.falhas.append((e.caminho, T("não está no pacote oficial", "not in the official package")))
                continue
            da_lista = _item_da_lista(raiz, e)
            if da_lista is not None:
                escrever(T("Baixando ", "Downloading ") + f"{e.caminho} ({tamanho_legivel(e.tamanho)})...", "cinza")
                b = barra(e.caminho.rsplit("/", 1)[-1]) if barra else None
                try:
                    baixador.baixar(raiz, da_lista, b)
                except baixador.ErroDownload as erro:
                    r.falhas.append((e.caminho, str(erro)))
                    continue
                finally:
                    if b is not None and hasattr(b, "fim"):
                        b.fim()
                r.recuperados.append(e.caminho)
                continue
            if not itens_pasta:
                r.falhas.append((e.caminho, T("só dá para baixar pela versão oficial no GitHub",
                                              "can only be downloaded from the official version on GitHub")))
                continue
            item = atualizacao.item_por_nome(itens_pasta, e.caminho.rsplit("/", 1)[-1])
            if item is None:
                r.falhas.append((e.caminho, T("não está entre os arquivos da versão oficial no GitHub",
                                              "not among the official version's files on GitHub")))
                continue
            livre = shutil.disk_usage(raiz).free
            if livre < e.tamanho + FOLGA_DE_ESPACO:
                r.falhas.append((e.caminho, T(f"espaço insuficiente no HD ({tamanho_legivel(livre)} livres)",
                                              f"not enough space on the drive ({tamanho_legivel(livre)} free)")))
                continue
            escrever(T("Baixando ", "Downloading ") + f"{e.caminho} ({tamanho_legivel(e.tamanho)})...", "cinza")
            b = barra(e.caminho.rsplit("/", 1)[-1]) if barra else None
            try:
                baixar(item.url, destino, e.tamanho, e.sha256, b)
            finally:
                if b is not None and hasattr(b, "fim"):
                    b.fim()
            r.recuperados.append(e.caminho)
        except atualizacao.ErroAtualizacao as erro:
            r.falhas.append((e.caminho, str(erro)))
        except OSError as erro:
            r.falhas.append((e.caminho, T(f"não foi possível gravar: {erro}", f"could not write: {erro}")))
    return r
