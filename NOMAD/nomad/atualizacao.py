"""
Atualização do próprio Nomad (/atualizar).

Por que o pacote é ASSINADO:
  Trocar o código do Nomad por um arquivo baixado da internet é o jeito mais
  fácil de transformar o Nomad num vírus. Por isso o pacote oficial leva uma
  assinatura digital Ed25519. A chave PRIVADA só existe como segredo no GitHub
  do autor e só é usada pelo GitHub Actions, depois da aprovação dele
  (assinar.py, fora da pasta NOMAD). O Nomad confere com a chave PÚBLICA
  (chave_publica.py): qualquer um atualiza para a versão oficial sem senha,
  mas nenhum PC consegue criar um pacote oficial.

O cabeçalho também leva a "assinatura_codigo": a assinatura do autor sobre a
lista de hashes do código (integridade.mensagem_de_codigo). Depois de uma
atualização oficial, ela é gravada no manifesto local, e o Nomad continua se
apresentando como OFICIAL.

Formato do pacote (.nomad):
    NOMADPKG2\\n
    {cabeçalho JSON: versão, data, tamanho e SHA-256 do zip}\\n
    {assinatura Ed25519 do (MAGICO + cabeçalho), em hexadecimal}\\n
    {bytes do zip}

De onde vem: GitHub Releases. A fonte oficial é um repositório (dono/repo) em
nomad/fonte_oficial.json, dentro do código assinado. O Nomad lista as
Releases públicas e baixa o NOMAD_<versão>.nomad de versão mais nova.

Versão OFICIAL x NÃO OFICIAL:
- "Oficial" = pacote com a assinatura do autor. Da fonte oficial, SÓ pacote
  oficial é aceito: se a conta for invadida e o arquivo trocado, o Nomad recusa.
- Uma versão não oficial (arquivo .nomad/.zip do PC ou Release de outro
  repositório do GitHub) pode ser instalada, mas só depois de um aviso forte e
  de o usuário digitar NAO OFICIAL.
- Em qualquer caso, o conteúdo precisa ser o Nomad: o download é interrompido
  logo nos primeiros bytes se o link apontar para uma página, um arquivo
  qualquer ou nada; e o zip precisa ter a estrutura e a versão do Nomad.

Regras da atualização:
- Só o USUÁRIO aciona (comando interno). A IA nunca participa.
- Download só por HTTPS e só de endereços do GitHub (inclusive redirecionamentos).
- Recusa versões iguais ou mais velhas que a atual (impede "voltar" para uma
  versão antiga com falhas conhecidas).
- O pacote só pode trazer o código (nomad/) e os arquivos da raiz
  (iniciar_nomad.bat, verificar_pc.bat, README.md). Motor, modelos, Python,
  logs, quarentena e configuração nunca são tocados.
- Backup antes de trocar; se qualquer passo falhar, tudo volta como estava.
- No fim, o manifesto é refeito (com a assinatura do código, se oficial) e o
  Nomad fecha para abrir com o código novo.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import stat
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from . import ed25519
from .integridade import (ErroIntegridade, assinar_codigo, conferir_assinatura, entradas_de_bytes,
                          validar_caminho_relativo)

MAGICO = b"NOMADPKG2\n"
MAGICOS_ANTIGOS = (b"NOMADPKG1\n",)          # formato antigo (HMAC): só como NÃO oficial
TAMANHO_MAXIMO_PACOTE = 200 * 1024 * 1024
TAMANHO_MAXIMO_CABECALHO = 64 * 1024
PASTAS_EXTRAS = ("motor", "modelo")          # arquivos grandes que ficam fora do pacote (baixados à parte)
LIMITE_EXTRAS = 200
TAMANHO_MAXIMO_EXTRA = 64 * 1024 ** 3
LIMITE_ARQUIVOS = 3000
LIMITE_TOTAL = 150 * 1024 * 1024
LIMITE_POR_ARQUIVO = 30 * 1024 * 1024
ARQUIVOS_RAIZ = ("iniciar_nomad.bat", "verificar_pc.bat", "README.md")
PASTA_CODIGO = "nomad"
OBRIGATORIOS = ("nomad/__init__.py", "nomad/inicio.py", "nomad/integridade.py", "nomad/chave_publica.py")
IGNORADOS = ("nomad/manifesto.json",)     # o manifesto é refeito no fim
ARQUIVO_FONTE_OFICIAL = "nomad/fonte_oficial.json"
INICIO_ZIP = b"PK\x03\x04"
# O GitHub entrega os arquivos de Release a partir do armazenamento dele (redirecionamento).
HOSTS_GITHUB = ("github.com", "api.github.com", "objects.githubusercontent.com",
                "release-assets.githubusercontent.com")
BACKUPS_MANTIDOS = 3
_VERSAO = re.compile(r'^VERSAO\s*=\s*"([^"\\]{1,40})"\s*$', re.MULTILINE)
_DONO_GITHUB = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO_GITHUB = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
LIMITE_RELEASES = 30
LIMITE_ARQUIVOS_RELEASE = 100
_NOME_VERSAO = re.compile(r"^NOMAD_(\d{1,4}\.\d{1,4}(?:\.\d{1,4})?[0-9A-Za-z\-]{0,40})\.(nomad|zip)$", re.IGNORECASE)
TAMANHO_MAXIMO_LISTAGEM = 4 * 1024 * 1024


class ErroAtualizacao(Exception):
    pass


class ErroAssinatura(ErroAtualizacao):
    pass


class ErroNaoENomad(ErroAtualizacao):
    """O link ou arquivo não contém o Nomad (página, arquivo qualquer, vazio)."""


def versao_tupla(texto: str) -> tuple[int, int, int] | None:
    """Versão para comparar. Formato atual: "5.6" (etapa.atualização); o antigo "0.5.5" também vale.

    "5.6" vira (5, 6, 0), então qualquer versão do formato novo é mais nova que as antigas (0.x.y).
    """
    m = re.match(r"^(\d{1,4})\.(\d{1,4})(?:\.(\d{1,4}))?(?![\d.])", texto or "")
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)


# ---------------------------------------------------------------------------
# Conteúdo do zip (validado)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Conteudo:
    versao: str
    arquivos: dict[str, bytes]          # caminho relativo ("nomad/x.py") → bytes


def ler_zip(dados: bytes) -> Conteudo:
    try:
        zf = zipfile.ZipFile(io.BytesIO(dados))
        infos = zf.infolist()
    except (zipfile.BadZipFile, OSError, ValueError):
        raise ErroAtualizacao("o arquivo não é um zip válido") from None
    if len(infos) > LIMITE_ARQUIVOS:
        raise ErroAtualizacao("o zip tem arquivos demais")
    nomes = [i.filename for i in infos]
    tira_raiz = bool(nomes) and all(n.startswith("NOMAD/") for n in nomes)

    arquivos: dict[str, bytes] = {}
    vistos: set[str] = set()
    total = 0
    for info in infos:
        nome = info.filename[len("NOMAD/"):] if tira_raiz else info.filename
        if not nome or nome in ("/",):
            continue
        if "\\" in nome or nome.startswith("/") or ":" in nome or "\x00" in nome:
            raise ErroAtualizacao(f"caminho proibido dentro do zip: {info.filename!r}")
        modo = (info.external_attr >> 16) & 0o170000
        if modo == stat.S_IFLNK:
            raise ErroAtualizacao(f"o zip contém um link: {info.filename!r}")
        partes = nome.rstrip("/").split("/")
        if any(p in ("", ".", "..") for p in partes):
            raise ErroAtualizacao(f"caminho proibido dentro do zip: {info.filename!r}")
        rel = "/".join(partes)
        if info.is_dir():
            continue                      # pastas vazias (modelo/, pcs/...) não importam
        if rel in IGNORADOS:
            continue
        if not (rel in ARQUIVOS_RAIZ or (partes[0] == PASTA_CODIGO and len(partes) >= 2)):
            raise ErroAtualizacao(f"o pacote tenta alterar {rel}, que fica fora do código do Nomad")
        if "__pycache__" in partes or rel.lower().endswith((".pyc", ".pyo")):
            raise ErroAtualizacao(f"o pacote contém código compilado: {rel}")
        try:
            validar_caminho_relativo(rel)
        except ErroIntegridade as e:
            raise ErroAtualizacao(str(e)) from None
        if rel.casefold() in vistos:
            raise ErroAtualizacao(f"arquivo repetido no zip: {rel}")
        vistos.add(rel.casefold())
        if info.file_size > LIMITE_POR_ARQUIVO:
            raise ErroAtualizacao(f"arquivo grande demais no zip: {rel}")
        total += info.file_size
        if total > LIMITE_TOTAL:
            raise ErroAtualizacao("o conteúdo do zip é grande demais")
        try:
            with zf.open(info) as f:
                conteudo = f.read(LIMITE_POR_ARQUIVO + 1)
        except (zipfile.BadZipFile, OSError, ValueError, RuntimeError):
            raise ErroAtualizacao(f"arquivo corrompido no zip: {rel}") from None
        if len(conteudo) != info.file_size:
            raise ErroAtualizacao(f"tamanho inconsistente no zip: {rel}")
        arquivos[rel] = conteudo

    faltando = [o for o in OBRIGATORIOS if o not in arquivos]
    if faltando:
        raise ErroAtualizacao(f"o zip não parece ser o Nomad (faltam {', '.join(faltando)})")
    m = _VERSAO.search(arquivos["nomad/__init__.py"].decode("utf-8", errors="replace"))
    if not m or versao_tupla(m.group(1)) is None:
        raise ErroAtualizacao("não foi possível ler a versão em nomad/__init__.py")
    return Conteudo(m.group(1), arquivos)


# ---------------------------------------------------------------------------
# Pacote assinado
# ---------------------------------------------------------------------------
def _mensagem(cabecalho: bytes) -> bytes:
    # O cabeçalho inclui o tamanho e o SHA-256 do zip: assinar o cabeçalho = assinar o zip.
    return MAGICO + cabecalho


@dataclass(frozen=True)
class Extra:
    """Arquivo esperado no HD (motor, modelo...) com o hash assinado no pacote oficial."""
    caminho: str
    tamanho: int
    sha256: str


def extras_do_manifesto(manifesto) -> list[Extra]:
    """Motor e modelos do HD de quem empacota, com os hashes do manifesto dele."""
    saida = []
    for e in manifesto.arquivos.values():
        if e.caminho.split("/", 1)[0].casefold() in PASTAS_EXTRAS:
            saida.append(Extra(e.caminho, e.tamanho, e.sha256))
    return sorted(saida, key=lambda x: x.caminho.casefold())[:LIMITE_EXTRAS]


def _validar_extras(bruto: object) -> tuple[Extra, ...]:
    if bruto is None:
        return ()
    if not isinstance(bruto, list) or len(bruto) > LIMITE_EXTRAS:
        raise ErroAtualizacao("lista de arquivos extras inválida no pacote")
    saida = []
    for item in bruto:
        if not isinstance(item, dict):
            raise ErroAtualizacao("lista de arquivos extras inválida no pacote")
        rel, tam, sha = item.get("caminho"), item.get("tamanho"), item.get("sha256")
        try:
            rel = validar_caminho_relativo(rel)
        except ErroIntegridade as e:
            raise ErroAtualizacao(str(e)) from None
        if (rel.split("/", 1)[0].casefold() not in PASTAS_EXTRAS or not isinstance(tam, int) or isinstance(tam, bool)
                or not 0 <= tam <= TAMANHO_MAXIMO_EXTRA or not isinstance(sha, str)
                or not re.fullmatch(r"[0-9a-f]{64}", sha)):
            raise ErroAtualizacao(f"arquivo extra inválido no pacote: {rel}")
        saida.append(Extra(rel, tam, sha))
    return tuple(saida)


def eh_pacote_publico(conteudo: Conteudo) -> bool:
    """O código do pacote é a distribuição pública? (distribuicao.py com DESENVOLVEDOR = False)"""
    dados = conteudo.arquivos.get("nomad/distribuicao.py", b"").replace(b"\r\n", b"\n")
    return b"\nDESENVOLVEDOR = False\n" in dados


def criar_pacote(zip_bytes: bytes, semente: bytes, extras: list[Extra] | tuple[Extra, ...] = ()) -> tuple[bytes, Conteudo]:
    """Cria o pacote OFICIAL. `semente` = chave privada (só no GitHub, assinar.py). `extras` = motor e modelos."""
    conteudo = ler_zip(zip_bytes)
    cabecalho = json.dumps({
        "formato": 2,
        "versao": conteudo.versao,
        "criado_em": datetime.now().astimezone().isoformat(timespec="seconds"),
        "tamanho": len(zip_bytes),
        "sha256": hashlib.sha256(zip_bytes).hexdigest(),
        "extras": [{"caminho": e.caminho, "tamanho": e.tamanho, "sha256": e.sha256} for e in extras],
        "assinatura_codigo": assinar_codigo(semente, entradas_de_bytes(conteudo.arquivos)),
    }, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    if len(cabecalho) > TAMANHO_MAXIMO_CABECALHO:
        raise ErroAtualizacao("arquivos extras demais para um pacote")
    assinatura = ed25519.assinar(semente, _mensagem(cabecalho)).hex().encode("ascii")
    return MAGICO + cabecalho + b"\n" + assinatura + b"\n" + zip_bytes, conteudo


def _partes(dados: bytes, magico: bytes) -> tuple[bytes, bytes, bytes]:
    cabecalho, sep1, resto = dados[len(magico):].partition(b"\n")
    assinatura, sep2, zip_bytes = resto.partition(b"\n")
    if not sep1 or not sep2 or len(cabecalho) > TAMANHO_MAXIMO_CABECALHO:
        raise ErroNaoENomad("pacote malformado: não parece ser o Nomad.")
    return cabecalho, assinatura, zip_bytes


def abrir_pacote(dados: bytes, chave_publica: bytes) -> tuple[dict, Conteudo]:
    """Abre um pacote OFICIAL. Lança ErroAssinatura se a assinatura não for do autor."""
    if not dados.startswith(MAGICO):
        raise _pagina_ou_nada(dados) if not dados.startswith(MAGICOS_ANTIGOS) else \
            ErroAssinatura("pacote no formato antigo, sem a assinatura oficial nova")
    cabecalho, assinatura, zip_bytes = _partes(dados, MAGICO)
    # A assinatura é conferida ANTES de qualquer outra leitura do conteúdo.
    try:
        bruta = bytes.fromhex(assinatura.decode("ascii"))
    except (UnicodeDecodeError, ValueError):
        bruta = b""
    if not ed25519.conferir(chave_publica, _mensagem(cabecalho), bruta):
        raise ErroAssinatura("assinatura inválida: este pacote não foi criado pelo autor do Nomad "
                             "(ou foi alterado depois).")
    try:
        cab = json.loads(cabecalho)
    except ValueError:
        raise ErroAtualizacao("cabeçalho do pacote ilegível") from None
    if (not isinstance(cab, dict) or cab.get("formato") != 2 or cab.get("tamanho") != len(zip_bytes)
            or cab.get("sha256") != hashlib.sha256(zip_bytes).hexdigest()):
        raise ErroAtualizacao("o cabeçalho do pacote não confere com o conteúdo")
    conteudo = ler_zip(zip_bytes)
    if conteudo.versao != cab.get("versao"):
        raise ErroAtualizacao("a versão do cabeçalho não confere com a do código")
    cab["extras"] = _validar_extras(cab.get("extras"))
    assinatura = cab.get("assinatura_codigo")
    if assinatura is not None and not conferir_assinatura(chave_publica, entradas_de_bytes(conteudo.arquivos),
                                                          assinatura if isinstance(assinatura, str) else None):
        raise ErroAtualizacao("a assinatura do código no pacote não confere com o conteúdo")
    cab["assinatura_codigo"] = assinatura
    return cab, conteudo


def _pagina_ou_nada(dados: bytes) -> ErroNaoENomad:
    inicio = dados[:1024].lstrip().lower()
    if not dados:
        return ErroNaoENomad("o link não devolveu nada (arquivo vazio ou removido).")
    if inicio.startswith((b"<!doctype", b"<html")) or b"<html" in inicio:
        return ErroNaoENomad("o link devolveu uma página da web, não o Nomad (versão apagada, repositório "
                             "privado ou link errado).")
    return ErroNaoENomad("o arquivo do link não tem nada a ver com o Nomad.")


def conferir_inicio(primeiros: bytes) -> None:
    """Chamado com os primeiros bytes do download: só continua se for um pacote ou um zip."""
    if not primeiros.startswith((MAGICO, INICIO_ZIP, *MAGICOS_ANTIGOS)):
        raise _pagina_ou_nada(primeiros)


@dataclass(frozen=True)
class Abertura:
    conteudo: Conteudo
    oficial: bool              # True = assinatura do autor conferida
    formato: str               # "pacote" | "zip"
    extras: tuple[Extra, ...] = ()     # só em pacotes oficiais (hashes assinados)
    assinatura_codigo: str | None = None   # só em pacotes oficiais: vai para o manifesto local


def abrir(dados: bytes, chave_publica: bytes) -> Abertura:
    """Abre um pacote (.nomad) ou um zip e diz se é OFICIAL. Lança erro se não for o Nomad."""
    for antigo in MAGICOS_ANTIGOS:
        if dados.startswith(antigo):
            return Abertura(_ler_zip_do_nomad(_partes(dados, antigo)[2]), False, "pacote")
    if dados.startswith(MAGICO):
        try:
            cab, conteudo = abrir_pacote(dados, chave_publica)
            return Abertura(conteudo, True, "pacote", cab["extras"], cab["assinatura_codigo"])
        except ErroAssinatura:
            pass
        except ErroNaoENomad:
            raise
        except ErroAtualizacao as e:
            raise ErroNaoENomad(f"pacote inválido: {e}") from None
        # Pacote de outra pessoa (ou alterado): estrutura conferida, mas NÃO é oficial.
        return Abertura(_ler_zip_do_nomad(_partes(dados, MAGICO)[2]), False, "pacote")
    if dados.startswith(INICIO_ZIP):
        return Abertura(_ler_zip_do_nomad(dados), False, "zip")
    raise _pagina_ou_nada(dados)


def _ler_zip_do_nomad(zip_bytes: bytes) -> Conteudo:
    try:
        return ler_zip(zip_bytes)
    except ErroAtualizacao as e:
        raise ErroNaoENomad(f"o arquivo não é o Nomad: {e}") from None


# ---------------------------------------------------------------------------
# Fonte oficial (nomad/fonte_oficial.json, dentro do código assinado)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Fonte:
    """Um repositório do GitHub (dono/repo) de onde vêm as versões."""
    dono: str
    repo: str

    @property
    def texto(self) -> str:
        return f"{self.dono}/{self.repo}"

    def mesma(self, outra: "Fonte | None") -> bool:
        return outra is not None and (self.dono.casefold(), self.repo.casefold()) == \
            (outra.dono.casefold(), outra.repo.casefold())


@dataclass(frozen=True)
class Alvo:
    fonte: Fonte
    url_arquivo: str | None = None      # link direto de um arquivo de Release; None = a versão mais nova


def _fonte(dono: str, repo: str) -> Fonte:
    if not _DONO_GITHUB.match(dono or "") or not _REPO_GITHUB.match(repo or "") or repo in (".", ".."):
        raise ErroAtualizacao("repositório do GitHub inválido")
    return Fonte(dono, repo.removesuffix(".git"))


def ler_alvo(texto: str) -> Alvo:
    """Entende 'dono/repo', o link do repositório, da página de Releases ou de um arquivo de Release."""
    texto = (texto or "").strip()
    if not texto.lower().startswith("https://"):
        partes = texto.split("/")
        if len(partes) == 2 and "." not in partes[0] and ":" not in texto and "\\" not in texto:
            return Alvo(_fonte(*partes))
        raise ErroAtualizacao("informe um link do GitHub (https://github.com/dono/repositorio) "
                              "ou um arquivo .nomad/.zip que exista")
    try:
        partes = urlsplit(texto)
    except ValueError:
        raise ErroAtualizacao("link inválido") from None
    if (partes.hostname or "").lower() != "github.com" or partes.port not in (None, 443):
        raise ErroAtualizacao("o link precisa ser do GitHub (https://github.com/...)")
    caminho = [p for p in partes.path.split("/") if p]
    if len(caminho) < 2:
        raise ErroAtualizacao("o link do GitHub precisa ter o dono e o repositório")
    fonte = _fonte(caminho[0], caminho[1])
    resto = caminho[2:]
    if len(resto) == 4 and resto[0] == "releases" and resto[1] == "download":
        if not _NOME_VERSAO.match(resto[3]):
            raise ErroAtualizacao("o arquivo do link não é um pacote do Nomad (NOMAD_<versão>.nomad ou .zip)")
        return Alvo(fonte, f"https://github.com/{fonte.texto}/releases/download/{resto[2]}/{resto[3]}")
    if resto and resto[0] not in ("releases", "tree", "blob"):
        raise ErroAtualizacao("não entendi esse link do GitHub: use o link do repositório ou de um arquivo de Release")
    return Alvo(fonte)


def fonte_oficial(raiz: Path) -> Fonte | None:
    p = Path(raiz) / ARQUIVO_FONTE_OFICIAL
    try:
        if p.is_symlink() or p.stat().st_size > 8192:
            return None
        texto = json.loads(p.read_text(encoding="utf-8")).get("repositorio")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(texto, str):
        return None
    try:
        alvo = ler_alvo(texto)
    except ErroAtualizacao:
        return None
    return alvo.fonte if alvo.url_arquivo is None else None


def registrar_historico(pasta: Path, registro: dict) -> None:
    """Anota cada atualização em pcs/<id>/atualizacoes/historico.jsonl (oficial ou não)."""
    try:
        pasta = Path(pasta)
        if pasta.is_symlink():
            return
        pasta.mkdir(parents=True, exist_ok=True)
        linha = {"data": datetime.now().astimezone().isoformat(timespec="seconds"), **registro}
        with open(pasta / "historico.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(linha, ensure_ascii=False) + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Download do GitHub (Releases)
# ---------------------------------------------------------------------------
def host_permitido(url: str) -> bool:
    try:
        partes = urlsplit(url)
        porta = partes.port
    except ValueError:
        return False
    return partes.scheme == "https" and (partes.hostname or "").lower() in HOSTS_GITHUB and porta in (None, 443)


class _SoGitHub(urllib.request.HTTPRedirectHandler):
    """O GitHub redireciona os arquivos de Release para o armazenamento dele: só esses endereços são seguidos."""
    def redirect_request(self, req, fp, code, msg, headers, novo_url):
        if not host_permitido(novo_url):
            raise ErroAtualizacao(f"o download tentou ir para fora do GitHub ({urlsplit(novo_url).hostname})")
        return super().redirect_request(req, fp, code, msg, headers, novo_url)


@dataclass(frozen=True)
class ItemRelease:
    nome: str
    url: str
    tamanho: int
    tag: str
    versao: str | None = None          # só nos arquivos NOMAD_<versão>.nomad/.zip


def _abrir_url(url: str):
    if not host_permitido(url):
        raise ErroAtualizacao("só é permitido baixar do GitHub")
    abridor = urllib.request.build_opener(_SoGitHub())
    cabecalhos = {"User-Agent": "Nomad-atualizador"}
    if (urlsplit(url).hostname or "").lower() == "api.github.com":
        cabecalhos["Accept"] = "application/vnd.github+json"
    return abridor.open(urllib.request.Request(url, headers=cabecalhos), timeout=60)


def _erro_http(e: urllib.error.HTTPError, oque: str) -> ErroAtualizacao:
    if e.code == 404:
        return ErroNaoENomad(f"{oque} não existe no GitHub (link errado, versão apagada ou repositório privado).")
    if e.code in (403, 429):
        return ErroAtualizacao("o GitHub limitou os acessos deste computador por um tempo. Tente de novo mais tarde.")
    return ErroAtualizacao(f"o GitHub respondeu com erro {e.code}")


def ler_releases(dados: object, fonte: Fonte) -> list[ItemRelease]:
    """Arquivos das Releases publicadas (sem rascunhos nem pré-versões). Tudo que vem da internet é filtrado."""
    itens: list[ItemRelease] = []
    if not isinstance(dados, list):
        return itens
    prefixo = f"/{fonte.dono}/{fonte.repo}/releases/download/".casefold()
    for release in dados[:LIMITE_RELEASES]:
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            continue
        tag = release.get("tag_name")
        assets = release.get("assets")
        if not isinstance(tag, str) or not isinstance(assets, list):
            continue
        for a in assets[:LIMITE_ARQUIVOS_RELEASE]:
            if not isinstance(a, dict):
                continue
            nome, url, tamanho = a.get("name"), a.get("browser_download_url"), a.get("size")
            if (not isinstance(nome, str) or not isinstance(url, str) or not isinstance(tamanho, int)
                    or isinstance(tamanho, bool) or tamanho < 0 or not nome or len(nome) > 200
                    or any(c in nome for c in '/\\\x00')):
                continue
            if not host_permitido(url) or (urlsplit(url).hostname or "").lower() != "github.com" \
                    or not urlsplit(url).path.casefold().startswith(prefixo):
                continue
            m = _NOME_VERSAO.match(nome)
            versao = m.group(1) if m and versao_tupla(m.group(1)) is not None else None
            itens.append(ItemRelease(nome, url, tamanho, tag, versao))
    return itens


def listar_versoes(fonte: Fonte) -> list[ItemRelease]:
    """Arquivos das Releases públicas de um repositório do GitHub."""
    url = f"https://api.github.com/repos/{fonte.texto}/releases?per_page={LIMITE_RELEASES}"
    try:
        with _abrir_url(url) as resposta:
            bruto = resposta.read(TAMANHO_MAXIMO_LISTAGEM + 1)
    except ErroAtualizacao:
        raise
    except urllib.error.HTTPError as e:
        raise _erro_http(e, f"o repositório {fonte.texto}") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ErroAtualizacao(f"não foi possível acessar o GitHub (sem internet?): {getattr(e, 'reason', e)}") from None
    if len(bruto) > TAMANHO_MAXIMO_LISTAGEM:
        raise ErroNaoENomad("a lista de versões do GitHub é grande demais.")
    try:
        dados = json.loads(bruto)
    except ValueError:
        raise ErroAtualizacao("o GitHub devolveu uma lista de versões ilegível") from None
    return ler_releases(dados, fonte)


def escolher_mais_nova(itens: list[ItemRelease], so_pacotes: bool) -> ItemRelease | None:
    validos = [i for i in itens if i.versao is not None
               and (not so_pacotes or i.nome.lower().endswith(".nomad"))]
    return max(validos, key=lambda i: versao_tupla(i.versao), default=None)


def da_mesma_versao(itens: list[ItemRelease], item: ItemRelease | None) -> list[ItemRelease]:
    """Os arquivos publicados junto com o pacote escolhido (motor, modelos...)."""
    return [i for i in itens if item is not None and i.tag == item.tag]


def item_por_nome(itens: list[ItemRelease], nome: str) -> ItemRelease | None:
    """O arquivo com este nome (sem diferenciar maiúsculas). Nome repetido = ambíguo = None."""
    achados = [i for i in itens if i.nome.casefold() == nome.casefold()]
    return achados[0] if len(achados) == 1 else None


def baixar_para_arquivo(url: str, destino: Path, tamanho: int, sha256: str,
                        progresso: Callable[[int, int], None] | None = None) -> None:
    """Baixa um arquivo grande (motor, modelo) direto para o disco e só o coloca no lugar se o
    tamanho e o SHA-256 baterem com o esperado. Se não bater, apaga o que baixou."""
    destino = Path(destino)
    temporario = destino.with_name(destino.name + ".nomad_baixando")
    hasher, lidos = hashlib.sha256(), 0
    try:
        destino.parent.mkdir(parents=True, exist_ok=True)
        if destino.parent.is_symlink():
            raise ErroAtualizacao(f"a pasta de {destino.name} foi trocada por um link")
        with _abrir_url(url) as resposta, open(temporario, "wb") as saida:
            while True:
                bloco = resposta.read(4 * 1024 * 1024)
                if not bloco:
                    break
                lidos += len(bloco)
                if lidos > tamanho:
                    raise ErroAtualizacao("o arquivo baixado é maior que o esperado")
                hasher.update(bloco)
                saida.write(bloco)
                if progresso:
                    progresso(lidos, tamanho)
        if lidos != tamanho or hasher.hexdigest() != sha256:
            raise ErroAtualizacao("o arquivo baixado não confere com a assinatura oficial (foi trocado ou veio "
                                  "corrompido); ele foi descartado")
        os.replace(temporario, destino)
    except ErroAtualizacao:
        _apagar(temporario)
        raise
    except urllib.error.HTTPError as e:
        _apagar(temporario)
        raise _erro_http(e, "o arquivo") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        _apagar(temporario)
        raise ErroAtualizacao(f"não foi possível baixar: {getattr(e, 'reason', e)}") from None


def _apagar(p: Path) -> None:
    try:
        p.unlink()
    except OSError:
        pass


def baixar_arquivo(url: str, progresso: Callable[[int, int], None] | None = None) -> bytes:
    """Baixa um pacote do Nomad (até 200 MB) para a memória, parando logo se não for o Nomad."""
    try:
        with _abrir_url(url) as resposta:
            total = int(resposta.headers.get("Content-Length") or 0)
            if total > TAMANHO_MAXIMO_PACOTE:
                raise ErroAtualizacao("o arquivo é grande demais para ser um pacote do Nomad")
            partes, lidos, conferido = [], 0, False
            while True:
                bloco = resposta.read(1024 * 1024)
                if not bloco:
                    break
                lidos += len(bloco)
                if not conferido and lidos >= 64:
                    # Interrompe logo no começo se não for o Nomad (página, arquivo qualquer...).
                    conferir_inicio(b"".join(partes) + bloco)
                    conferido = True
                if lidos > TAMANHO_MAXIMO_PACOTE:
                    raise ErroAtualizacao("o download passou do tamanho máximo de um pacote")
                partes.append(bloco)
                if progresso:
                    progresso(lidos, total or lidos)
    except ErroAtualizacao:
        raise
    except urllib.error.HTTPError as e:
        raise _erro_http(e, "o arquivo") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ErroAtualizacao(f"não foi possível baixar (sem internet?): {getattr(e, 'reason', e)}") from None
    dados = b"".join(partes)
    conferir_inicio(dados)        # vazio ou menor que 64 bytes
    return dados


# ---------------------------------------------------------------------------
# Onde atualizar (este Nomad ou outra cópia, ex.: outro HD)
# ---------------------------------------------------------------------------
def localizar_nomad(caminho: str) -> Path:
    """Pasta raiz de um Nomad (a que tem iniciar_nomad.bat e nomad/). Aceita também a pasta acima dela."""
    texto = (caminho or "").strip().strip('"')
    if not texto:
        raise ErroAtualizacao("nenhum caminho informado")
    base = Path(texto)
    if not base.is_absolute():
        raise ErroAtualizacao("informe o caminho completo (ex.: E:\\NOMAD)")
    for candidato in (base, base / "NOMAD"):
        try:
            if (not candidato.is_symlink() and (candidato / "iniciar_nomad.bat").is_file()
                    and (candidato / PASTA_CODIGO / "__init__.py").is_file()):
                return candidato.resolve()
        except OSError:
            continue
    raise ErroAtualizacao(f"não encontrei um Nomad em {texto} (procure a pasta que tem o iniciar_nomad.bat)")


def versao_instalada(raiz: Path) -> str:
    """Versão de um Nomad lida do nomad/__init__.py (só leitura do texto, nada é executado)."""
    try:
        texto = (Path(raiz) / PASTA_CODIGO / "__init__.py").read_text(encoding="utf-8", errors="replace")[:20000]
    except OSError as e:
        raise ErroAtualizacao(f"não foi possível ler a versão do Nomad em {raiz}: {e}") from None
    m = _VERSAO.search(texto)
    if not m or versao_tupla(m.group(1)) is None:
        raise ErroAtualizacao(f"não foi possível ler a versão do Nomad em {raiz}")
    return m.group(1)


# ---------------------------------------------------------------------------
# Plano e aplicação
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Plano:
    versao_atual: str
    versao_nova: str
    alterados: tuple[str, ...]
    adicionados: tuple[str, ...]
    removidos: tuple[str, ...]


def _arquivos_atuais(raiz: Path) -> dict[str, Path]:
    raiz = Path(raiz)
    atuais: dict[str, Path] = {}
    for nome in ARQUIVOS_RAIZ:
        p = raiz / nome
        if p.is_file() and not p.is_symlink():
            atuais[nome] = p
    for atual, pastas, arquivos in os.walk(raiz / PASTA_CODIGO, followlinks=False):
        pastas[:] = [d for d in pastas if not (Path(atual) / d).is_symlink()]
        for a in arquivos:
            p = Path(atual) / a
            rel = p.relative_to(raiz).as_posix()
            if rel not in IGNORADOS and not p.is_symlink():
                atuais[rel] = p
    return atuais


def planejar(raiz: Path, conteudo: Conteudo, versao_atual: str) -> Plano:
    atuais = _arquivos_atuais(raiz)
    novos_cf = {r.casefold(): r for r in conteudo.arquivos}
    atuais_cf = {r.casefold(): r for r in atuais}
    alterados, adicionados = [], []
    for cf, rel in sorted(novos_cf.items()):
        if cf in atuais_cf:
            if atuais[atuais_cf[cf]].read_bytes() != conteudo.arquivos[rel]:
                alterados.append(rel)
        else:
            adicionados.append(rel)
    # Arquivos da raiz (iniciar_nomad.bat...) nunca são apagados: um pacote sem eles só não os troca.
    removidos = sorted(atuais_cf[cf] for cf in set(atuais_cf) - set(novos_cf) if atuais_cf[cf] not in ARQUIVOS_RAIZ)
    return Plano(versao_atual, conteudo.versao, tuple(alterados), tuple(adicionados), tuple(removidos))


def _gravavel(p: Path) -> None:
    try:
        if p.exists():
            os.chmod(p, stat.S_IREAD | stat.S_IWRITE)
    except OSError:
        pass


def _tirar_do_caminho(arquivo: Path, destino: Path) -> None:
    """Move um arquivo em uso (biblioteca .pyd carregada) para a pasta do backup, no mesmo HD."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    os.replace(arquivo, destino)


def aplicar(raiz: Path, conteudo: Conteudo, pasta_backups: Path, versao_atual: str) -> Path:
    """Troca o código. Devolve a pasta do backup. Em caso de erro, desfaz tudo e lança ErroAtualizacao."""
    raiz = Path(raiz)
    pasta_backups = Path(pasta_backups)
    if pasta_backups.is_symlink():
        raise ErroAtualizacao("a pasta de backups foi trocada por um link")
    pasta_backups.mkdir(parents=True, exist_ok=True)
    carimbo = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = pasta_backups / f"backup_{re.sub(r'[^0-9A-Za-z.]', '_', versao_atual)}_{carimbo}"

    atuais = _arquivos_atuais(raiz)
    manifesto = raiz / IGNORADOS[0]
    if manifesto.is_file():
        atuais[IGNORADOS[0]] = manifesto
    for rel, p in atuais.items():
        destino = backup / rel
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, destino)

    novos_cf = {r.casefold() for r in conteudo.arquivos}
    criados: list[Path] = []
    try:
        em_uso = backup / "_em_uso"
        for rel, p in atuais.items():
            if rel.casefold() not in novos_cf and rel != IGNORADOS[0] and rel not in ARQUIVOS_RAIZ:
                _gravavel(p)
                try:
                    p.unlink()
                except PermissionError:
                    _tirar_do_caminho(p, em_uso / rel)
        for rel, dados in conteudo.arquivos.items():
            alvo = raiz / rel
            alvo.parent.mkdir(parents=True, exist_ok=True)
            if not alvo.exists():
                criados.append(alvo)
            elif alvo.is_file() and not alvo.is_symlink() and alvo.read_bytes() == dados:
                continue                      # igual: não regrava (uma biblioteca carregada nem poderia ser trocada)
            temporario = alvo.with_name(alvo.name + ".nomad_tmp")
            temporario.write_bytes(dados)
            _gravavel(alvo)
            try:
                os.replace(temporario, alvo)
            except PermissionError:
                if not alvo.exists():
                    raise
                _tirar_do_caminho(alvo, em_uso / rel)      # .pyd em uso: o Windows deixa MOVER, não sobrescrever
                os.replace(temporario, alvo)
    except Exception as e:  # noqa: BLE001 — qualquer falha desfaz tudo
        _restaurar(raiz, backup, criados)
        raise ErroAtualizacao(f"falha ao aplicar a atualização ({type(e).__name__}: {e}). "
                              "Tudo foi restaurado como estava.") from None

    antigos = sorted((p for p in pasta_backups.glob("backup_*") if p.is_dir() and not p.is_symlink()),
                     key=lambda p: p.stat().st_mtime)
    for velho in antigos[:-BACKUPS_MANTIDOS]:
        shutil.rmtree(velho, ignore_errors=True)
    return backup


def _restaurar(raiz: Path, backup: Path, criados: list[Path]) -> None:
    for p in criados:
        try:
            _gravavel(p)
            p.unlink()
        except OSError:
            pass
    for atual, _pastas, arquivos in os.walk(backup):
        for a in arquivos:
            origem = Path(atual) / a
            destino = raiz / origem.relative_to(backup)
            try:
                destino.parent.mkdir(parents=True, exist_ok=True)
                _gravavel(destino)
                shutil.copy2(origem, destino)
            except OSError:
                pass
    for p in raiz.rglob("*.nomad_tmp"):
        try:
            p.unlink()
        except OSError:
            pass
