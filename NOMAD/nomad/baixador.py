"""
Downloads do motor de IA e dos modelos (Etapa C).

A lista oficial fica em nomad/downloads.json, DENTRO do código: ela é coberta
pela assinatura do GitHub, como todo o código. Para cada arquivo, a lista diz
o endereço, o tamanho e o SHA-256. Um arquivo baixado só entra no Nomad se o
tamanho e o SHA-256 baterem; antes disso, nada dele é executado.

Regras:
- só HTTPS, e só GitHub (motor KoboldCpp) e Hugging Face (modelos), inclusive
  nos redirecionamentos;
- confere o espaço livre antes de começar;
- baixa para config/baixando/<item>.parcial e continua de onde parou se a
  internet cair (ou na próxima vez, se o usuário cancelar);
- depois de conferido, o arquivo vai para o lugar certo e entra no manifesto
  com os hashes. A assinatura do código continua valendo: o Nomad continua
  OFICIAL depois do download.
"""
from __future__ import annotations

import json
import os
import shutil
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from . import integridade
from .idioma import T

REL_LISTA = "nomad/downloads.json"
PASTA_PARCIAIS = ("config", "baixando")
HOSTS_PERMITIDOS = frozenset({"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com",
                              "huggingface.co"})
SUFIXOS_PERMITIDOS = (".hf.co",)                 # armazenamento do Hugging Face (cdn-lfs.hf.co, cas-bridge.xethub.hf.co)
PASTAS_DESTINO = ("motor/", "modelo/")
MARGEM_ESPACO = 200 * 1024 * 1024                # sobra mínima no disco depois do download
TAMANHO_PEDACO = 1024 * 1024
TENTATIVAS = 4                                   # quedas de internet seguidas antes de desistir
ESPERA_ENTRE_TENTATIVAS = 3.0
TEMPO_LIMITE = 60

Progresso = Callable[[int, int], None]


class ErroDownload(Exception):
    pass


@dataclass(frozen=True)
class Item:
    chave: str
    url: str
    tamanho: int
    sha256: str
    destino: str          # relativo à raiz, ex.: "motor/koboldcpp.exe"
    fonte: str = ""


def host_permitido(url: str) -> bool:
    partes = urlsplit(url)
    host = (partes.hostname or "").lower()
    return partes.scheme == "https" and (host in HOSTS_PERMITIDOS or host.endswith(SUFIXOS_PERMITIDOS))


def carregar_lista(raiz: Path) -> dict[str, Item]:
    """Lê e valida a lista oficial. Qualquer item estranho invalida a lista inteira."""
    try:
        dados = json.loads((Path(raiz) / REL_LISTA).read_text(encoding="utf-8"))
        brutos = dados["itens"]
        if not isinstance(brutos, dict):
            raise TypeError
    except FileNotFoundError:
        raise ErroDownload(T("a lista de downloads não existe", "the download list is missing")) from None
    except (OSError, ValueError, KeyError, TypeError):
        raise ErroDownload(T("a lista de downloads está ilegível", "the download list is unreadable")) from None
    itens: dict[str, Item] = {}
    for chave, d in brutos.items():
        try:
            item = Item(chave, d["url"], d["tamanho"], d["sha256"], d["destino"], d.get("fonte", ""))
            ok = (host_permitido(item.url) and isinstance(item.tamanho, int) and item.tamanho > 0
                  and integridade._hex64(item.sha256) and item.destino.startswith(PASTAS_DESTINO))
            integridade.validar_caminho_relativo(item.destino)
        except (KeyError, TypeError, AttributeError, integridade.ManifestoInvalido):
            ok = False
        if not ok:
            raise ErroDownload(T(f"item inválido na lista de downloads: {chave}",
                                 f"invalid item in the download list: {chave}"))
        itens[chave] = item
    return itens


class _SoPermitidos(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, novo_url):
        if not host_permitido(novo_url):
            raise ErroDownload(T(f"o download tentou ir para um endereço não permitido ({urlsplit(novo_url).hostname})",
                                 f"the download tried to go to a non-allowed address ({urlsplit(novo_url).hostname})"))
        return super().redirect_request(req, fp, code, msg, headers, novo_url)


def _abrir(url: str, inicio: int):
    if not host_permitido(url):
        raise ErroDownload(T("endereço de download não permitido", "download address not allowed"))
    cab = {"User-Agent": "Nomad"}
    if inicio:
        cab["Range"] = f"bytes={inicio}-"
    return urllib.request.build_opener(_SoPermitidos()).open(urllib.request.Request(url, headers=cab),
                                                             timeout=TEMPO_LIMITE)


def caminho_parcial(raiz: Path, item: Item) -> Path:
    return Path(raiz).joinpath(*PASTA_PARCIAIS, f"{item.chave}.parcial")


def ja_baixado(raiz: Path, item: Item) -> int:
    try:
        return caminho_parcial(raiz, item).stat().st_size
    except OSError:
        return 0


def espaco_livre(raiz: Path) -> int | None:
    try:
        return shutil.disk_usage(raiz).free
    except OSError:
        return None


def falta_espaco(raiz: Path, itens: list[Item]) -> int:
    """Quantos bytes faltam no disco para baixar estes itens (0 = cabe)."""
    livre = espaco_livre(raiz)
    if livre is None:
        return 0
    preciso = sum(i.tamanho - min(ja_baixado(raiz, i), i.tamanho) for i in itens) + MARGEM_ESPACO
    return max(0, preciso - livre)


def baixar(raiz: Path, item: Item, progresso: Progresso | None = None, abrir=_abrir,
           esperar: Callable[[float], None] = time.sleep) -> integridade.Entrada:
    """Baixa, confere e coloca no lugar. KeyboardInterrupt (Cancelar/Parar) deixa o .parcial para continuar depois."""
    raiz = Path(raiz)
    parcial = caminho_parcial(raiz, item)
    try:
        parcial.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise ErroDownload(T(f"não foi possível criar a pasta de downloads ({e})",
                             f"could not create the download folder ({e})")) from None
    if falta_espaco(raiz, [item]):
        raise ErroDownload(T("não há espaço livre suficiente no disco", "not enough free disk space"))
    quedas = 0
    while True:
        feito = ja_baixado(raiz, item)
        if feito > item.tamanho:
            parcial.unlink(missing_ok=True)
            feito = 0
        if feito == item.tamanho:
            break
        try:
            _receber(abrir, item, parcial, feito, progresso)
            quedas = 0
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code not in (408, 429, 500, 502, 503, 504):
                raise ErroDownload(T(f"o servidor respondeu com erro {e.code}",
                                     f"the server answered with error {e.code}")) from None
            if isinstance(e, PermissionError):
                raise ErroDownload(T("sem permissão para gravar na pasta do Nomad",
                                     "no permission to write to the Nomad folder")) from None
            quedas += 1
            if quedas >= TENTATIVAS:
                raise ErroDownload(T("a internet caiu e não voltou. O que já foi baixado fica guardado: "
                                     "tente de novo depois.",
                                     "the internet dropped and did not come back. What was downloaded is kept: "
                                     "try again later.")) from None
            esperar(ESPERA_ENTRE_TENTATIVAS)
    return _conferir_e_instalar(raiz, item, parcial)


def _receber(abrir, item: Item, parcial: Path, feito: int, progresso: Progresso | None) -> None:
    with abrir(item.url, feito) as r:
        status = getattr(r, "status", 200)
        if feito and status != 206:              # o servidor não continuou de onde parou: recomeça
            feito = 0
        with open(parcial, "ab" if feito else "wb") as f:
            if progresso:
                progresso(feito, item.tamanho)
            while True:
                dados = r.read(TAMANHO_PEDACO)
                if not dados:
                    break
                feito += len(dados)
                if feito > item.tamanho:
                    raise ErroDownload(T("o arquivo baixado é maior do que o esperado",
                                         "the downloaded file is larger than expected"))
                f.write(dados)
                if progresso:
                    progresso(feito, item.tamanho)
    if feito < item.tamanho:
        raise ConnectionError("download incompleto")


def _conferir_e_instalar(raiz: Path, item: Item, parcial: Path) -> integridade.Entrada:
    grande = item.tamanho > integridade.LIMITE_ARQUIVO_GRANDE
    contador = integridade._Contador(item.tamanho, None)
    tamanho, sha, blocos = integridade._calcular_hash(parcial, grande, integridade.TAMANHO_BLOCO, contador)
    if (tamanho, sha) != (item.tamanho, item.sha256):
        parcial.unlink(missing_ok=True)
        raise ErroDownload(T("o arquivo baixado não confere com a lista oficial (SHA-256 diferente). "
                             "Ele foi apagado sem ser usado.",
                             "the downloaded file does not match the official list (different SHA-256). "
                             "It was deleted without being used."))
    destino = raiz / item.destino
    try:
        destino.parent.mkdir(parents=True, exist_ok=True)
        os.replace(parcial, destino)
    except OSError as e:
        raise ErroDownload(T(f"não foi possível colocar o arquivo no lugar ({e})",
                             f"could not move the file into place ({e})")) from None
    return integridade.Entrada(item.destino, tamanho, sha, blocos)


def registrar(raiz: Path, manifesto: integridade.Manifesto,
              entradas: list[integridade.Entrada]) -> integridade.Manifesto:
    """Põe os arquivos baixados no manifesto. A assinatura cobre só o código (nomad/): continua valendo."""
    arquivos = dict(manifesto.arquivos)
    for e in entradas:
        arquivos[e.caminho.casefold()] = e
    novo = replace(manifesto, arquivos=arquivos)
    integridade.salvar_manifesto(raiz, novo)
    return novo


def diferentes_da_lista(raiz: Path, manifesto: integridade.Manifesto) -> list[str]:
    """Arquivos de motor/modelo no lugar de um item da lista, mas com outro SHA-256 (só aviso no /status)."""
    try:
        lista = carregar_lista(raiz)
    except ErroDownload:
        return []
    diferentes = []
    for item in lista.values():
        e = manifesto.arquivos.get(item.destino.casefold())
        if e is not None and e.sha256 != item.sha256:
            diferentes.append(item.destino)
    return diferentes


def mb(n: int) -> str:
    if n >= 1024 ** 3:
        return T(f"{n / 1024 ** 3:.1f}".replace(".", ","), f"{n / 1024 ** 3:.1f}") + " GB"
    return f"{max(1, round(n / 1024 ** 2))} MB"
