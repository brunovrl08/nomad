"""
Autoproteção do Nomad: manifesto de hashes e verificação de integridade.

O HD do Nomad passa por PCs possivelmente infectados. Um vírus pode alterar,
adicionar ou apagar arquivos do próprio Nomad. Para detectar isso:

- O manifesto.json guarda o tamanho e o hash SHA-256 de TODOS os arquivos do
  Nomad (código, Python, motor, ferramentas, modelos, assinaturas). Ficam de
  fora só as pastas de dados que mudam sozinhas: pcs/, quarentena/ e config/.
- Ao iniciar, tudo é comparado com o manifesto. Se algo foi alterado,
  adicionado ou removido, o Nomad NÃO inicia e mostra exatamente o que mudou.
- Arquivos grandes (modelos .gguf de vários GB) têm o hash guardado em blocos
  de 16 MB. Na inicialização são conferidos o tamanho, o primeiro e o último
  bloco e alguns blocos sorteados (sorteio novo a cada vez, para que um
  atacante não saiba onde mexer). A conferência completa pode rodar em
  segundo plano ou com /verificar_completo.
- A "impressão digital" é um resumo curto do manifesto inteiro. O dono anota
  a impressão digital num lugar fora do HD; se um vírus alterar o Nomad E
  refizer o manifesto, a impressão digital muda e o dono percebe.

Limite honesto: este código também está no HD. Um atacante que altere este
arquivo pode fazê-lo mentir. Por isso existem três camadas: a impressão
digital anotada fora do HD, as permissões NTFS (protecao_hd.py), que impedem
alterações em outros PCs, e o importador verificado (inicio.py), que confere
cada módulo no momento em que é carregado.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Mapping

from . import VERSAO, ed25519

NOME_MANIFESTO = "manifesto.json"
REL_MANIFESTO = "nomad/manifesto.json"
VERSAO_MANIFESTO = 1
TAMANHO_BLOCO = 16 * 1024 * 1024            # 16 MB
LIMITE_ARQUIVO_GRANDE = 256 * 1024 * 1024   # acima disso, hash por blocos
BLOCOS_SORTEADOS = 6
TAMANHO_LEITURA = 1024 * 1024
TAMANHO_MAXIMO_MANIFESTO = 50 * 1024 * 1024

# Pastas de primeiro nível que mudam durante o uso e por isso não entram no manifesto.
PASTAS_DE_DADOS = frozenset({"pcs", "quarentena", "config"})
# Itens que o Windows cria na raiz de uma unidade (só ignorados se o Nomad estiver na raiz).
ITENS_DO_WINDOWS_NA_RAIZ = frozenset({"system volume information", "$recycle.bin", "autorun.inf"})
# Arquivo do instalador na raiz (local.py): muda a cada atualização, fica fora do manifesto.
ARQUIVO_INSTALACAO = "instalacao.json"
# Assinatura do autor: cobre o CÓDIGO (tudo dentro de nomad/, menos o próprio manifesto).
PREFIXO_CODIGO = "nomad/"
MAGICO_ASSINATURA = b"NOMADMAN1\n"
# Arquivos que o Explorer cria sozinho; não são executados por nada.
ARQUIVOS_IGNORADOS = frozenset({"thumbs.db", "desktop.ini", "ehthumbs.db"})

EXT_PYTHON = frozenset({"py", "pyw", "pth"})
EXT_COMPILADO = frozenset({"pyc", "pyo"})
EXT_EXECUTAVEL = frozenset({"exe", "dll", "pyd", "sys", "bat", "cmd", "ps1", "vbs", "vbe", "js", "jse",
                            "wsf", "hta", "lnk", "scr", "com", "pif", "msi", "cpl", "jar"})

Progresso = Callable[[int, int], None]


class ErroIntegridade(Exception):
    """Problema ao gerar, gravar ou ler o manifesto."""


class ManifestoAusente(ErroIntegridade):
    pass


class ManifestoInvalido(ErroIntegridade):
    pass


# ---------------------------------------------------------------------------
# Manifesto
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Entrada:
    caminho: str                         # relativo à raiz, com "/" (ex.: "nomad/porteiro.py")
    tamanho: int
    sha256: str
    blocos: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Manifesto:
    arquivos: Mapping[str, Entrada]      # chave: caminho.casefold() (o Windows não diferencia maiúsculas)
    gerado_em: str
    versao_nomad: str
    tamanho_bloco: int = TAMANHO_BLOCO
    assinatura: str | None = None        # Ed25519 do autor sobre o código (hex), ou None = não oficial

    @property
    def impressao_digital(self) -> str:
        return calcular_impressao(self.arquivos.values(), self.tamanho_bloco)

    @property
    def bytes_total(self) -> int:
        return sum(e.tamanho for e in self.arquivos.values())

    def para_json(self) -> dict:
        arquivos = {}
        for e in sorted(self.arquivos.values(), key=lambda x: x.caminho.casefold()):
            d: dict = {"tamanho": e.tamanho, "sha256": e.sha256}
            if e.blocos is not None:
                d["blocos"] = list(e.blocos)
            arquivos[e.caminho] = d
        return {
            "_aviso": "Gerado pelo Nomad. NÃO edite à mão: use /assinar_manifesto.",
            "versao": VERSAO_MANIFESTO,
            "versao_nomad": self.versao_nomad,
            "gerado_em": self.gerado_em,
            "algoritmo": "sha256",
            "tamanho_bloco": self.tamanho_bloco,
            "impressao_digital": self.impressao_digital,
            **({"assinatura_codigo": self.assinatura} if self.assinatura else {}),
            "arquivos": arquivos,
        }


def calcular_impressao(entradas: Iterable[Entrada], tamanho_bloco: int) -> str:
    """Resumo curto (80 bits) de todo o conteúdo do manifesto. Não inclui a data."""
    itens = sorted(entradas, key=lambda e: e.caminho.casefold())
    canonico = json.dumps(
        {"versao": VERSAO_MANIFESTO, "tamanho_bloco": tamanho_bloco,
         "arquivos": [[e.caminho, e.tamanho, e.sha256, list(e.blocos or ())] for e in itens]},
        ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8")
    h = hashlib.sha256(canonico).hexdigest().upper()[:20]
    return "-".join(h[i:i + 4] for i in range(0, 20, 4))


# ---------------------------------------------------------------------------
# Assinatura do autor sobre o código
# ---------------------------------------------------------------------------
def entradas_de_codigo(entradas: Iterable[Entrada]) -> list[Entrada]:
    """Só os arquivos de nomad/ (o código). Motor, modelos e Python têm hashes próprios no pacote."""
    return [e for e in entradas if e.caminho.casefold().startswith(PREFIXO_CODIGO)
            and e.caminho.casefold() != REL_MANIFESTO]


def mensagem_de_codigo(entradas: Iterable[Entrada]) -> bytes:
    """O que o autor assina: o SHA-256 da lista (caminho, tamanho, sha256) de todo o código.

    Não inclui data nem versão: a versão já está dentro do nomad/__init__.py, que faz parte da lista.
    Assim, a mesma assinatura vale para qualquer cópia com exatamente o mesmo código.
    """
    itens = sorted(entradas_de_codigo(entradas), key=lambda e: e.caminho.casefold())
    canonico = json.dumps([[e.caminho, e.tamanho, e.sha256] for e in itens],
                          ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return MAGICO_ASSINATURA + hashlib.sha256(canonico).hexdigest().encode("ascii")


def entradas_de_bytes(arquivos: Mapping[str, bytes]) -> list[Entrada]:
    """Entradas calculadas direto dos bytes (ex.: do zip de um pacote, antes de gravar no disco)."""
    return [Entrada(rel, len(b), hashlib.sha256(b).hexdigest()) for rel, b in arquivos.items()]


def assinar_codigo(semente: bytes, entradas: Iterable[Entrada]) -> str:
    return ed25519.assinar(semente, mensagem_de_codigo(entradas)).hex()


def conferir_assinatura(chave_publica: bytes, entradas: Iterable[Entrada], assinatura: str | None) -> bool:
    if not assinatura:
        return False
    try:
        bruta = bytes.fromhex(assinatura)
    except ValueError:
        return False
    return ed25519.conferir(chave_publica, mensagem_de_codigo(entradas), bruta)


def estado_assinatura(manifesto: Manifesto, chave_publica: bytes) -> str:
    """'oficial' (assinatura do autor confere), 'ausente' (versão não oficial) ou 'invalida' (adulterado)."""
    if not manifesto.assinatura:
        return "ausente"
    return "oficial" if conferir_assinatura(chave_publica, manifesto.arquivos.values(), manifesto.assinatura) \
        else "invalida"


def com_assinatura(manifesto: Manifesto, chave_publica: bytes, candidatas: Iterable[str | None]) -> Manifesto:
    """Põe no manifesto a primeira assinatura candidata que confere com o código dele (ou nenhuma)."""
    for assinatura in candidatas:
        if conferir_assinatura(chave_publica, manifesto.arquivos.values(), assinatura):
            return replace(manifesto, assinatura=assinatura)
    return replace(manifesto, assinatura=None)


def validar_caminho_relativo(rel: object) -> str:
    """Um caminho do manifesto nunca pode sair da raiz nem apontar para dados."""
    if not isinstance(rel, str) or not rel or len(rel) > 1024:
        raise ManifestoInvalido("caminho vazio ou longo demais")
    if rel.startswith("/") or "\\" in rel or ":" in rel:
        raise ManifestoInvalido(f"caminho não permitido: {rel!r}")
    partes = rel.split("/")
    for p in partes:
        if p in ("", ".", "..") or any(ord(c) < 32 for c in p):
            raise ManifestoInvalido(f"caminho não permitido: {rel!r}")
    if len(partes) > 1 and partes[0].casefold() in PASTAS_DE_DADOS:
        raise ManifestoInvalido(f"pasta de dados não entra no manifesto: {rel!r}")
    if rel.casefold() == REL_MANIFESTO:
        raise ManifestoInvalido("o manifesto não pode listar a si mesmo")
    return rel


def _hex64(v: object) -> bool:
    return isinstance(v, str) and len(v) == 64 and all(c in "0123456789abcdef" for c in v)


def _sem_duplicadas(pares: list) -> dict:
    d: dict = {}
    for k, v in pares:
        if k in d:
            raise ManifestoInvalido(f"campo repetido no manifesto: {k!r}")
        d[k] = v
    return d


def manifesto_de_json(dados: object) -> Manifesto:
    if not isinstance(dados, dict):
        raise ManifestoInvalido("o manifesto precisa ser um objeto JSON")
    if dados.get("versao") != VERSAO_MANIFESTO or dados.get("algoritmo") != "sha256":
        raise ManifestoInvalido("versão ou algoritmo do manifesto não suportado")
    bloco = dados.get("tamanho_bloco")
    if type(bloco) is not int or not 1024 <= bloco <= 1024 ** 3:
        raise ManifestoInvalido("tamanho_bloco inválido")
    brutos = dados.get("arquivos")
    if not isinstance(brutos, dict):
        raise ManifestoInvalido("'arquivos' ausente ou inválido")
    arquivos: dict[str, Entrada] = {}
    for rel, info in brutos.items():
        validar_caminho_relativo(rel)
        if not isinstance(info, dict) or not set(info) <= {"tamanho", "sha256", "blocos"}:
            raise ManifestoInvalido(f"entrada inválida: {rel!r}")
        tamanho, sha = info.get("tamanho"), info.get("sha256")
        if type(tamanho) is not int or tamanho < 0 or not _hex64(sha):
            raise ManifestoInvalido(f"entrada inválida: {rel!r}")
        blocos = info.get("blocos")
        if blocos is not None:
            esperado = max(1, -(-tamanho // bloco))
            if not isinstance(blocos, list) or len(blocos) != esperado or not all(_hex64(b) for b in blocos):
                raise ManifestoInvalido(f"blocos inválidos: {rel!r}")
            blocos = tuple(blocos)
        chave = rel.casefold()
        if chave in arquivos:
            raise ManifestoInvalido(f"arquivo repetido (maiúsculas/minúsculas): {rel!r}")
        arquivos[chave] = Entrada(rel, tamanho, sha, blocos)
    assinatura = dados.get("assinatura_codigo")
    if assinatura is not None and not (isinstance(assinatura, str) and len(assinatura) == 128
                                       and all(c in "0123456789abcdef" for c in assinatura)):
        raise ManifestoInvalido("assinatura_codigo inválida")
    m = Manifesto(arquivos, str(dados.get("gerado_em", "")), str(dados.get("versao_nomad", "")), bloco, assinatura)
    if dados.get("impressao_digital") != m.impressao_digital:
        raise ManifestoInvalido("a impressão digital gravada não confere com o conteúdo "
                                "(o manifesto foi editado fora do Nomad)")
    return m


def caminho_manifesto(raiz: Path) -> Path:
    return Path(raiz) / "nomad" / NOME_MANIFESTO


def carregar_manifesto(raiz: Path) -> Manifesto:
    caminho = caminho_manifesto(raiz)
    try:
        if os.path.islink(caminho):
            raise ManifestoInvalido("o manifesto foi trocado por um link")
        tamanho = caminho.stat().st_size
    except FileNotFoundError:
        raise ManifestoAusente("o arquivo nomad/manifesto.json não existe") from None
    except OSError as e:
        raise ManifestoInvalido(f"não foi possível ler o manifesto: {e}") from None
    if tamanho > TAMANHO_MAXIMO_MANIFESTO:
        raise ManifestoInvalido("o manifesto é grande demais")
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"), object_pairs_hook=_sem_duplicadas)
    except ManifestoInvalido:
        raise
    except (OSError, ValueError, RecursionError) as e:
        raise ManifestoInvalido(f"manifesto ilegível ou corrompido ({type(e).__name__})") from None
    return manifesto_de_json(dados)


def salvar_manifesto(raiz: Path, manifesto: Manifesto) -> None:
    """Grava de forma atômica (nunca deixa um manifesto pela metade)."""
    destino = caminho_manifesto(raiz)
    temporario = destino.with_name(".manifesto.json.tmp")
    texto = json.dumps(manifesto.para_json(), ensure_ascii=False, indent=1) + "\n"
    try:
        temporario.write_text(texto, encoding="utf-8")
        os.replace(temporario, destino)
    except PermissionError:
        raise ErroIntegridade("sem permissão para gravar o manifesto. A proteção do HD está ativa? "
                              "Rode /destravar, assine e depois /proteger de novo.") from None
    except OSError as e:
        raise ErroIntegridade(f"não foi possível gravar o manifesto: {e}") from None
    finally:
        try:
            temporario.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Listagem dos arquivos do Nomad (sem nunca seguir links)
# ---------------------------------------------------------------------------
@dataclass
class Listagem:
    arquivos: dict[str, str] = field(default_factory=dict)   # casefold → caminho relativo
    links: list[str] = field(default_factory=list)
    ilegiveis: list[str] = field(default_factory=list)


def _eh_link(entrada: os.DirEntry) -> bool:
    """Symlink ou junction. Arquivos do OneDrive (outro tipo de 'reparse point') NÃO contam."""
    try:
        if entrada.is_symlink():
            return True
        eh_junction = getattr(entrada, "is_junction", None)
        return bool(eh_junction and eh_junction())
    except OSError:
        return True


def eh_raiz_de_unidade(raiz: Path) -> bool:
    raiz = Path(raiz)
    return raiz.parent == raiz


def listar_arquivos(raiz: Path) -> Listagem:
    raiz = Path(raiz)
    na_raiz_da_unidade = eh_raiz_de_unidade(raiz)
    lst = Listagem()
    pilha: list[tuple[str, str]] = [(str(raiz), "")]
    while pilha:
        pasta, prefixo = pilha.pop()
        try:
            with os.scandir(pasta) as it:
                entradas = list(it)
        except OSError:
            lst.ilegiveis.append(prefixo.rstrip("/") or ".")
            continue
        for e in entradas:
            rel = prefixo + e.name
            nome = e.name.casefold()
            topo = prefixo == ""
            if _eh_link(e):
                lst.links.append(rel)
                continue
            try:
                eh_pasta = e.is_dir(follow_symlinks=False)
            except OSError:
                lst.ilegiveis.append(rel)
                continue
            if eh_pasta:
                if topo and (nome in PASTAS_DE_DADOS or (na_raiz_da_unidade and nome in ITENS_DO_WINDOWS_NA_RAIZ)):
                    continue
                pilha.append((e.path, rel + "/"))
            elif (rel.casefold() != REL_MANIFESTO and nome not in ARQUIVOS_IGNORADOS
                  and not (topo and nome == ARQUIVO_INSTALACAO)):
                lst.arquivos[rel.casefold()] = rel
    return lst


# ---------------------------------------------------------------------------
# Hash
# ---------------------------------------------------------------------------
class _Contador:
    def __init__(self, total: int, progresso: Progresso | None) -> None:
        self.total, self.feito, self._cb = total, 0, progresso

    def somar(self, n: int) -> None:
        self.feito += n
        if self._cb:
            self._cb(self.feito, self.total)


def _calcular_hash(caminho: Path, com_blocos: bool, tamanho_bloco: int,
                   contador: _Contador) -> tuple[int, str, tuple[str, ...] | None]:
    total = hashlib.sha256()
    blocos: list[str] = []
    atual = hashlib.sha256()
    no_bloco = tamanho = 0
    with open(caminho, "rb", buffering=0) as f:
        while True:
            dados = f.read(TAMANHO_LEITURA)
            if not dados:
                break
            total.update(dados)
            tamanho += len(dados)
            contador.somar(len(dados))
            if com_blocos:
                pos = 0
                while pos < len(dados):
                    pedaco = dados[pos:pos + tamanho_bloco - no_bloco]
                    atual.update(pedaco)
                    no_bloco += len(pedaco)
                    pos += len(pedaco)
                    if no_bloco == tamanho_bloco:
                        blocos.append(atual.hexdigest())
                        atual, no_bloco = hashlib.sha256(), 0
    if com_blocos and (no_bloco or not blocos):
        blocos.append(atual.hexdigest())
    return tamanho, total.hexdigest(), tuple(blocos) if com_blocos else None


def _conferir_por_amostragem(caminho: Path, entrada: Entrada, tamanho_bloco: int, sorteio: random.Random,
                             quantidade: int, contador: _Contador) -> bool:
    assert entrada.blocos is not None
    n = len(entrada.blocos)
    escolhidos = {0, n - 1} | set(sorteio.sample(range(n), min(quantidade, n)))
    with open(caminho, "rb", buffering=0) as f:
        for i in sorted(escolhidos):
            f.seek(i * tamanho_bloco)
            dados = f.read(tamanho_bloco)
            contador.somar(len(dados))
            if hashlib.sha256(dados).hexdigest() != entrada.blocos[i]:
                return False
    return True


def gerar_manifesto(raiz: Path, progresso: Progresso | None = None,
                    limite_grande: int = LIMITE_ARQUIVO_GRANDE, tamanho_bloco: int = TAMANHO_BLOCO) -> Manifesto:
    raiz = Path(raiz)
    lst = listar_arquivos(raiz)
    if lst.links:
        raise ErroIntegridade("há links/junctions dentro do Nomad (remova-os antes de assinar): "
                              + ", ".join(lst.links[:5]))
    if lst.ilegiveis:
        raise ErroIntegridade("não foi possível ler: " + ", ".join(lst.ilegiveis[:5]))
    tamanhos = {}
    for rel in lst.arquivos.values():
        tamanhos[rel] = (raiz / rel).stat().st_size
    contador = _Contador(sum(tamanhos.values()), progresso)
    arquivos: dict[str, Entrada] = {}
    for rel in sorted(lst.arquivos.values(), key=str.casefold):
        validar_caminho_relativo(rel)
        tamanho, sha, blocos = _calcular_hash(raiz / rel, tamanhos[rel] > limite_grande, tamanho_bloco, contador)
        arquivos[rel.casefold()] = Entrada(rel, tamanho, sha, blocos)
    agora = datetime.now().astimezone().isoformat(timespec="seconds")
    return Manifesto(arquivos, agora, VERSAO, tamanho_bloco)


# ---------------------------------------------------------------------------
# Verificação
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Problema:
    tipo: str          # alterado | adicionado | removido | link | ilegivel
    caminho: str
    detalhe: str


@dataclass(frozen=True)
class ResultadoVerificacao:
    ok: bool
    problemas: tuple[Problema, ...]
    arquivos_verificados: int
    bytes_lidos: int
    duracao: float
    modo: str
    por_amostragem: tuple[str, ...] = ()     # arquivos grandes conferidos só por amostragem


def _detalhe_adicionado(rel: str) -> str:
    nome = rel.rsplit("/", 1)[-1]
    ext = nome.rsplit(".", 1)[-1].casefold() if "." in nome else ""
    if "__pycache__" in rel.casefold() or ext in EXT_COMPILADO:
        return "código Python compilado: o Python poderia executá-lo no lugar do código verificado"
    if ext in EXT_PYTHON:
        return "código Python que não faz parte do Nomad"
    if ext in EXT_EXECUTAVEL:
        return "programa ou script que não faz parte do Nomad"
    return "arquivo que não faz parte do Nomad"


def verificar(raiz: Path, manifesto: Manifesto, modo: str = "inicio", progresso: Progresso | None = None,
              sorteio: random.Random | None = None, blocos_sorteados: int = BLOCOS_SORTEADOS) -> ResultadoVerificacao:
    """modo 'inicio': arquivos grandes por amostragem; modo 'completo': tudo, byte a byte."""
    if modo not in ("inicio", "completo"):
        raise ValueError("modo inválido")
    inicio = time.monotonic()
    raiz = Path(raiz)
    sorteio = sorteio or random.SystemRandom()
    lst = listar_arquivos(raiz)
    problemas: list[Problema] = []
    problemas += [Problema("link", r, "link/junction: pode desviar o Nomad para outros arquivos") for r in lst.links]
    problemas += [Problema("ilegivel", r, "não foi possível ler (sem permissão ou em uso)") for r in lst.ilegiveis]
    for chave in sorted(set(manifesto.arquivos) - set(lst.arquivos)):
        problemas.append(Problema("removido", manifesto.arquivos[chave].caminho, "arquivo do Nomad faltando"))
    for chave in sorted(set(lst.arquivos) - set(manifesto.arquivos)):
        rel = lst.arquivos[chave]
        problemas.append(Problema("adicionado", rel, _detalhe_adicionado(rel)))

    comuns = sorted(set(lst.arquivos) & set(manifesto.arquivos))
    total = sum(manifesto.arquivos[c].tamanho for c in comuns if not (modo == "inicio" and manifesto.arquivos[c].blocos))
    total += sum(min(manifesto.arquivos[c].tamanho, (blocos_sorteados + 2) * manifesto.tamanho_bloco)
                 for c in comuns if modo == "inicio" and manifesto.arquivos[c].blocos)
    contador = _Contador(total, progresso)
    amostrados: list[str] = []
    for chave in comuns:
        entrada = manifesto.arquivos[chave]
        caminho = raiz / lst.arquivos[chave]
        try:
            if caminho.stat().st_size != entrada.tamanho:
                problemas.append(Problema("alterado", entrada.caminho, "o tamanho mudou"))
                continue
            if entrada.blocos and modo == "inicio":
                if not _conferir_por_amostragem(caminho, entrada, manifesto.tamanho_bloco, sorteio,
                                                blocos_sorteados, contador):
                    problemas.append(Problema("alterado", entrada.caminho, "conteúdo diferente do assinado"))
                else:
                    amostrados.append(entrada.caminho)
                continue
            _, sha, blocos = _calcular_hash(caminho, entrada.blocos is not None, manifesto.tamanho_bloco, contador)
            if sha != entrada.sha256 or (entrada.blocos is not None and blocos != entrada.blocos):
                problemas.append(Problema("alterado", entrada.caminho, "conteúdo diferente do assinado"))
        except OSError:
            problemas.append(Problema("ilegivel", entrada.caminho, "não foi possível ler (sem permissão ou em uso)"))

    ordem = {"alterado": 0, "adicionado": 1, "removido": 2, "link": 3, "ilegivel": 4}
    problemas.sort(key=lambda p: (ordem[p.tipo], p.caminho.casefold()))
    return ResultadoVerificacao(not problemas, tuple(problemas), len(comuns), contador.feito,
                                time.monotonic() - inicio, modo, tuple(amostrados))


def verificar_arquivo(raiz: Path, manifesto: Manifesto, rel: str) -> bool:
    """Confere UM arquivo inteiro logo antes de usá-lo (ex.: antes de rodar uma ferramenta externa)."""
    entrada = manifesto.arquivos.get(rel.replace("\\", "/").casefold())
    if entrada is None:
        return False
    caminho = Path(raiz) / entrada.caminho
    try:
        if os.path.islink(caminho) or caminho.stat().st_size != entrada.tamanho:
            return False
        _, sha, _ = _calcular_hash(caminho, False, TAMANHO_BLOCO, _Contador(0, None))
    except OSError:
        return False
    return sha == entrada.sha256


TITULOS = {
    "alterado": "ALTERADOS",
    "adicionado": "ADICIONADOS (não fazem parte do Nomad)",
    "removido": "REMOVIDOS",
    "link": "LINKS SUSPEITOS",
    "ilegivel": "NÃO PUDERAM SER LIDOS",
}


def relatorio_problemas(resultado: ResultadoVerificacao, limite_por_tipo: int = 15) -> list[str]:
    linhas: list[str] = []
    for tipo, titulo in TITULOS.items():
        itens = [p for p in resultado.problemas if p.tipo == tipo]
        if not itens:
            continue
        linhas.append(f"{titulo} ({len(itens)}):")
        for p in itens[:limite_por_tipo]:
            linhas.append(f"  • {p.caminho} — {p.detalhe}")
        if len(itens) > limite_por_tipo:
            linhas.append(f"  … e mais {len(itens) - limite_por_tipo}")
    return linhas


# ---------------------------------------------------------------------------
# Assinatura (/assinar_manifesto) — só o USUÁRIO aciona, nunca o LLM
# ---------------------------------------------------------------------------
PALAVRA_ASSINAR = "ASSINAR"


def comparar(antigo: Manifesto | None, novo: Manifesto) -> dict[str, list[str]]:
    velhos = dict(antigo.arquivos) if antigo else {}
    novos = dict(novo.arquivos)
    return {
        "alterados": sorted((novos[c].caminho for c in set(velhos) & set(novos)
                             if (velhos[c].sha256, velhos[c].tamanho) != (novos[c].sha256, novos[c].tamanho)),
                            key=str.casefold),
        "adicionados": sorted((novos[c].caminho for c in set(novos) - set(velhos)), key=str.casefold),
        "removidos": sorted((velhos[c].caminho for c in set(velhos) - set(novos)), key=str.casefold),
    }


def assinar(raiz: Path, perguntar: Callable[[str], str], mostrar: Callable[[str], None],
            progresso: Progresso | None = None, semente: bytes | None = None, **opcoes_geracao) -> bool:
    """Gera um manifesto novo a partir dos arquivos atuais, com confirmação forte. Devolve True se assinou.

    Com `semente` (chave privada do autor, que só existe no GitHub), o código também recebe a assinatura Ed25519
    do autor, e o Nomad passa a se apresentar como versão OFICIAL.
    """
    raiz = Path(raiz)
    mostrar("Calculando os hashes de todos os arquivos do Nomad...")
    novo = gerar_manifesto(raiz, progresso, **opcoes_geracao)
    if semente is not None:
        novo = replace(novo, assinatura=assinar_codigo(semente, novo.arquivos.values()))
    fim_da_barra = getattr(progresso, "fim", None)
    if fim_da_barra:
        fim_da_barra()                       # fecha a barra antes de escrever mais coisas
    try:
        antigo: Manifesto | None = carregar_manifesto(raiz)
        situacao = None
    except ManifestoAusente:
        antigo, situacao = None, "Não existe manifesto anterior (primeira assinatura)."
    except ManifestoInvalido as e:
        antigo, situacao = None, f"O manifesto atual é inválido: {e}."

    if (antigo is not None and antigo.impressao_digital == novo.impressao_digital
            and (semente is None or antigo.assinatura == novo.assinatura)):
        mostrar(f"Nada mudou desde a última assinatura. Impressão digital: {novo.impressao_digital}")
        return False

    mostrar("")
    if situacao:
        mostrar(situacao)
    dif = comparar(antigo, novo)
    if antigo is not None and antigo.impressao_digital == novo.impressao_digital:
        mostrar("Os arquivos não mudaram: só a assinatura do autor será gravada.")
    elif antigo is not None:
        for nome, itens in dif.items():
            if itens:
                mostrar(f"Arquivos {nome} ({len(itens)}):")
                for rel in itens[:15]:
                    mostrar(f"  • {rel}")
                if len(itens) > 15:
                    mostrar(f"  … e mais {len(itens) - 15}")
    else:
        mostrar(f"{len(novo.arquivos)} arquivos serão registrados.")
    mostrar("")
    mostrar("ATENÇÃO: assinar faz o Nomad confiar nos arquivos como estão AGORA.")
    mostrar("Assine SOMENTE se foi você quem atualizou o Nomad agora há pouco.")
    mostrar("Se você não sabe por que esses arquivos mudaram, NÃO assine: pode ser um vírus.")
    resposta = perguntar(f"Para assinar, digite {PALAVRA_ASSINAR} (em maiúsculas): ")
    if resposta.strip() != PALAVRA_ASSINAR:
        mostrar("Assinatura cancelada. Nada foi alterado.")
        return False
    salvar_manifesto(raiz, novo)
    mostrar("")
    if antigo is not None:
        mostrar(f"Impressão digital antiga: {antigo.impressao_digital}")
    mostrar(f"Impressão digital NOVA:   {novo.impressao_digital}")
    mostrar("Anote a impressão digital nova FORA do HD (papel ou celular).")
    mostrar("Se um dia o /status mostrar outra, alguém mexeu no Nomad.")
    return True
