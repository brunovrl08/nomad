"""
Proteção do HD do Nomad: permissões NTFS, atributo somente-leitura,
bloqueio de autorun e inspeção da raiz da unidade.

Como a proteção funciona (por que ela resiste a vírus em OUTROS PCs):

  As pastas do Nomad recebem permissões NTFS que dão a "Todos" apenas
  LEITURA E EXECUÇÃO, sem herdar nada da unidade. Só pcs/, quarentena/,
  assinaturas/ e config/ continuam graváveis.

  No Windows, quem pode mudar permissões é o DONO dos arquivos (ou um
  administrador). O dono é a conta do PC onde o Nomad foi copiado para o HD.
  Em qualquer outro PC, essa conta não existe: um vírus rodando como usuário
  comum ali não consegue gravar nas pastas do Nomad nem afrouxar as
  permissões. No seu próprio PC (onde você é o dono), você consegue
  desfazer a proteção com /destravar, para atualizar o Nomad.

  Limite honesto: um vírus rodando como ADMINISTRADOR consegue tomar posse e
  alterar qualquer coisa. Contra isso, a defesa é a verificação de
  integridade + a impressão digital anotada fora do HD.

O HD precisa estar formatado em NTFS (FAT32 e exFAT não têm permissões).
Todos os programas do Windows são chamados pelo caminho completo do System32,
nunca pelo PATH, que um vírus pode ter sequestrado.
"""
from __future__ import annotations

import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .integridade import PASTAS_DE_DADOS, eh_raiz_de_unidade

PASTAS_GRAVAVEIS = ("pcs", "quarentena", "assinaturas", "config")
ITENS_DO_WINDOWS_NA_RAIZ = frozenset({"system volume information", "$recycle.bin", "autorun.inf"})
SID_TODOS = "*S-1-1-0"                     # "Todos" (Everyone), igual em qualquer PC e idioma
DIREITOS_SO_LEITURA = frozenset({"0x1200a9", "0x120089", "FRFX", "FR", "GRGX", "GR"})

FILE_ATTRIBUTE_READONLY = 0x1
FILE_ATTRIBUTE_HIDDEN = 0x2
FILE_ATTRIBUTE_SYSTEM = 0x4

EXTENSOES_PERIGOSAS = frozenset({
    "lnk", "exe", "scr", "com", "pif", "bat", "cmd", "vbs", "vbe", "js", "jse", "wsf", "wsh",
    "ps1", "hta", "msi", "dll", "cpl", "jar", "url", "inf",
})

Mostrar = Callable[[str], None]


class ErroProtecao(Exception):
    pass


# ---------------------------------------------------------------------------
# Funções puras (testáveis em qualquer sistema)
# ---------------------------------------------------------------------------
def dacl_somente_leitura(sddl: str) -> bool:
    """Diz se uma DACL (em formato SDDL) é protegida e só permite leitura/execução.

    Exemplo de DACL protegida pelo Nomad: 'D:PAI(A;OICI;0x1200a9;;;WD)'.
    """
    m = re.search(r"D:([A-Z]*)((?:\([^)]*\))*)", sddl or "")
    if not m or "P" not in m.group(1):
        return False
    aces = re.findall(r"\(([^)]*)\)", m.group(2))
    if not aces:
        return False
    for ace in aces:
        campos = ace.split(";")
        if len(campos) < 6:
            return False
        tipo, direitos = campos[0].upper(), campos[2]
        if tipo == "D":                       # regra de NEGAR nunca dá permissão de escrita
            continue
        if tipo != "A":
            return False
        direitos = direitos.lower() if direitos.lower().startswith("0x") else direitos.upper()
        if direitos not in DIREITOS_SO_LEITURA:
            return False
    return True


@dataclass(frozen=True)
class Alerta:
    gravidade: str      # "alta" | "media"
    caminho: str
    motivo: str


def analisar_itens_da_raiz(itens: list[tuple[str, bool, int]], conhecidos: set[str]) -> list[Alerta]:
    """Procura itens estranhos na raiz do HD. itens = (nome, é_pasta, atributos do Windows)."""
    alertas: list[Alerta] = []
    for nome, eh_pasta, atributos in itens:
        cf = nome.casefold()
        if cf in conhecidos or cf in ("system volume information", "$recycle.bin"):
            continue
        if cf == "autorun.inf":
            if not eh_pasta:
                alertas.append(Alerta("alta", nome, "arquivo autorun.inf: tenta executar algo quando o HD é "
                                                    "conectado (truque comum de vírus de pendrive)"))
            continue
        ext = nome.rsplit(".", 1)[-1].casefold() if "." in nome else ""
        if not eh_pasta and ext in EXTENSOES_PERIGOSAS:
            motivo = ("atalho na raiz do HD: vírus de pendrive escondem as pastas e criam atalhos com o mesmo nome"
                      if ext == "lnk" else "programa ou script na raiz do HD que não faz parte do Nomad")
            alertas.append(Alerta("alta", nome, motivo))
        elif atributos & (FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM):
            alertas.append(Alerta("media", nome, "item oculto na raiz do HD"))
    return alertas


# ---------------------------------------------------------------------------
# Acesso ao Windows
# ---------------------------------------------------------------------------
def _kernel32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetSystemDirectoryW.argtypes = [wintypes.LPWSTR, wintypes.UINT]
    k.GetSystemDirectoryW.restype = wintypes.UINT
    k.GetSystemWindowsDirectoryW.argtypes = [wintypes.LPWSTR, wintypes.UINT]
    k.GetSystemWindowsDirectoryW.restype = wintypes.UINT
    k.GetVolumeInformationW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
                                        ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
                                        ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, wintypes.DWORD]
    k.GetVolumeInformationW.restype = wintypes.BOOL
    k.SetFileAttributesW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
    k.SetFileAttributesW.restype = wintypes.BOOL
    k.LocalFree.argtypes = [ctypes.c_void_p]
    k.LocalFree.restype = ctypes.c_void_p
    return k


def _exigir_windows() -> None:
    if os.name != "nt":
        raise ErroProtecao("a proteção do HD só funciona no Windows")


def _pasta_system32() -> Path:
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    if not _kernel32().GetSystemDirectoryW(buf, 32768):
        raise ErroProtecao("não foi possível localizar a pasta System32")
    return Path(buf.value)


def _unidade_do_windows() -> str:
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    if not _kernel32().GetSystemWindowsDirectoryW(buf, 32768):
        raise ErroProtecao("não foi possível localizar a pasta do Windows")
    return buf.value[:2].upper()


def sistema_de_arquivos(caminho: Path) -> str | None:
    """'NTFS', 'exFAT', 'FAT32'... ou None se não for possível descobrir."""
    if os.name != "nt":
        return None
    import ctypes
    raiz = Path(caminho).anchor
    nome_fs = ctypes.create_unicode_buffer(64)
    if not _kernel32().GetVolumeInformationW(raiz, None, 0, None, None, None, nome_fs, 64):
        return None
    return nome_fs.value


def esta_no_disco_do_sistema(caminho: Path) -> bool:
    if os.name != "nt":
        return False
    return Path(caminho).anchor[:2].upper() == _unidade_do_windows()


def ler_sddl(caminho: Path) -> str | None:
    """Permissões (DACL) de um arquivo/pasta, no formato texto SDDL (igual em qualquer idioma)."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    adv.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD,
                                          ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                          ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    adv.GetNamedSecurityInfoW.restype = wintypes.DWORD
    adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = wintypes.BOOL
    dacl, descritor, texto = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    se_file_object, dacl_info = 1, 4
    if adv.GetNamedSecurityInfoW(str(caminho), se_file_object, dacl_info, None, None,
                                 ctypes.byref(dacl), None, ctypes.byref(descritor)) != 0:
        return None
    try:
        if not adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(descritor, 1, dacl_info,
                                                                        ctypes.byref(texto), None):
            return None
        try:
            return ctypes.wstring_at(texto.value)
        finally:
            _kernel32().LocalFree(texto)
    finally:
        _kernel32().LocalFree(descritor)


def _icacls(*args: str) -> tuple[bool, str]:
    exe = _pasta_system32() / "icacls.exe"
    try:
        r = subprocess.run([str(exe), *args], capture_output=True, timeout=1800)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    saida = (r.stdout + r.stderr).decode("oem" if os.name == "nt" else "utf-8", errors="replace").strip()
    return r.returncode == 0, saida


def _definir_atributos(caminho: Path, atributos: int) -> bool:
    return bool(_kernel32().SetFileAttributesW(str(caminho), atributos))


def _eh_link(p: Path) -> bool:
    return p.is_symlink() or bool(getattr(os.path, "isjunction", lambda _x: False)(p))


# ---------------------------------------------------------------------------
# Itens do Nomad
# ---------------------------------------------------------------------------
def _itens_do_topo(raiz: Path) -> tuple[list[Path], list[Path], list[Path]]:
    """(pastas somente-leitura, pastas graváveis, arquivos da raiz). Ignora itens do Windows na raiz."""
    na_raiz = eh_raiz_de_unidade(raiz)
    leitura, gravaveis, arquivos = [], [], []
    for e in sorted(raiz.iterdir(), key=lambda p: p.name.casefold()):
        nome = e.name.casefold()
        if na_raiz and nome in ITENS_DO_WINDOWS_NA_RAIZ:
            continue
        if _eh_link(e):
            raise ErroProtecao(f"há um link na pasta do Nomad ({e.name}); remova antes de proteger")
        if e.is_dir():
            (gravaveis if nome in PASTAS_GRAVAVEIS or nome in PASTAS_DE_DADOS else leitura).append(e)
        else:
            arquivos.append(e)
    return leitura, gravaveis, arquivos


def _arquivos_dentro(pasta: Path):
    for atual, pastas, arquivos in os.walk(pasta, followlinks=False):
        pastas[:] = [p for p in pastas if not _eh_link(Path(atual) / p)]
        for a in arquivos:
            yield Path(atual) / a


def _marcar_somente_leitura(caminho: Path, ligar: bool) -> None:
    try:
        modo = stat.S_IREAD if ligar else (stat.S_IREAD | stat.S_IWRITE)
        os.chmod(caminho, modo)
    except OSError:
        pass


def _checar_pre_requisitos(raiz: Path, permitir_disco_do_sistema: bool) -> None:
    _exigir_windows()
    fs = sistema_de_arquivos(raiz)
    if fs != "NTFS":
        raise ErroProtecao(f"o HD precisa estar formatado em NTFS para ter permissões (está em {fs or 'desconhecido'})")
    if esta_no_disco_do_sistema(raiz) and not permitir_disco_do_sistema:
        raise ErroProtecao("o Nomad está no mesmo disco do Windows (modo de desenvolvimento). "
                           "A proteção é feita para o HD externo.")


def aplicar_protecao(raiz: Path, mostrar: Mostrar, permitir_disco_do_sistema: bool = False) -> bool:
    raiz = Path(raiz).resolve()
    _checar_pre_requisitos(raiz, permitir_disco_do_sistema)
    for nome in PASTAS_GRAVAVEIS:
        (raiz / nome).mkdir(exist_ok=True)
    leitura, gravaveis, arquivos_raiz = _itens_do_topo(raiz)
    falhas: list[str] = []

    def passo(descricao: str, *args: str) -> None:
        ok, saida = _icacls(*args)
        if not ok:
            falhas.append(f"{descricao}: {saida[-300:]}")

    mostrar("Marcando arquivos como somente leitura...")
    for pasta in leitura:
        for arq in _arquivos_dentro(pasta):
            _marcar_somente_leitura(arq, True)
    for arq in arquivos_raiz:
        _marcar_somente_leitura(arq, True)

    mostrar("Aplicando permissões NTFS (pode levar alguns minutos em pastas grandes)...")
    for pasta in leitura:
        passo(f"limpar {pasta.name}", str(pasta), "/reset", "/T", "/C", "/Q")
        passo(f"proteger {pasta.name}", str(pasta), "/inheritance:r", "/grant:r", f"{SID_TODOS}:(OI)(CI)(RX)", "/Q")
    for pasta in gravaveis:
        passo(f"limpar {pasta.name}", str(pasta), "/reset", "/T", "/C", "/Q")
        passo(f"liberar gravação em {pasta.name}", str(pasta), "/inheritance:r", "/grant:r",
              f"{SID_TODOS}:(OI)(CI)(M)", "/Q")
    # /reset antes de tudo: apaga permissões EXPLÍCITAS antigas (ex.: "acesso total para o usuário"),
    # que o /inheritance:r sozinho não remove.
    for arq in arquivos_raiz:
        passo(f"limpar {arq.name}", str(arq), "/reset", "/Q")
        passo(f"proteger {arq.name}", str(arq), "/inheritance:r", "/grant:r", f"{SID_TODOS}:(RX)", "/Q")
    if not eh_raiz_de_unidade(raiz):
        # A própria pasta do Nomad: ninguém consegue criar arquivos novos nela.
        passo("limpar a pasta do Nomad", str(raiz), "/reset", "/Q")
        passo("proteger a pasta do Nomad", str(raiz), "/inheritance:r", "/grant:r", f"{SID_TODOS}:(RX)", "/Q")

    # Confere o resultado em vez de confiar que deu certo.
    for item, sddl, ok in detalhes_protecao(raiz):
        if not ok:
            falhas.append(f"{item} continua com permissão de gravação ({sddl or 'ilegível'})")

    if not esta_no_disco_do_sistema(raiz):
        try:
            mostrar(criar_bloqueio_autorun(Path(raiz.anchor)))
        except ErroProtecao as e:
            falhas.append(str(e))

    if falhas:
        mostrar("Algumas partes não puderam ser protegidas (normalmente falta permissão de administrador "
                "ou os arquivos pertencem a outra conta):")
        for f in falhas:
            mostrar(f"  • {f}")
        return False
    mostrar("Proteção aplicada.")
    return True


def remover_protecao(raiz: Path, mostrar: Mostrar, permitir_disco_do_sistema: bool = True) -> bool:
    """Volta as permissões ao padrão da unidade, para atualizar o Nomad."""
    raiz = Path(raiz).resolve()
    _checar_pre_requisitos(raiz, permitir_disco_do_sistema)
    falhas: list[str] = []

    def passo(descricao: str, *args: str) -> None:
        ok, saida = _icacls(*args)
        if not ok:
            falhas.append(f"{descricao}: {saida[-300:]}")

    if not eh_raiz_de_unidade(raiz):
        passo("liberar a pasta do Nomad", str(raiz), "/reset", "/Q")
    leitura, gravaveis, arquivos_raiz = _itens_do_topo(raiz)
    for pasta in leitura + gravaveis:
        passo(f"liberar {pasta.name}", str(pasta), "/reset", "/T", "/C", "/Q")
    for arq in arquivos_raiz:
        passo(f"liberar {arq.name}", str(arq), "/reset", "/Q")
    for pasta in leitura:
        for arq in _arquivos_dentro(pasta):
            _marcar_somente_leitura(arq, False)
    for arq in arquivos_raiz:
        _marcar_somente_leitura(arq, False)

    if falhas:
        mostrar("Não foi possível liberar tudo. Rode como administrador ou no PC onde o Nomad foi copiado:")
        for f in falhas:
            mostrar(f"  • {f}")
        return False
    mostrar("Proteção removida. Depois de atualizar, rode /assinar_manifesto e /proteger.")
    return True


def detalhes_protecao(raiz: Path) -> list[tuple[str, str | None, bool]]:
    """Para cada item que deveria estar protegido: (nome, permissões em SDDL, está somente leitura?)."""
    raiz = Path(raiz).resolve()
    leitura, _, arquivos_raiz = _itens_do_topo(raiz)
    alvos = leitura + arquivos_raiz + ([] if eh_raiz_de_unidade(raiz) else [raiz])
    saida = []
    for a in alvos:
        sddl = ler_sddl(a)
        saida.append((a.name or str(a), sddl, dacl_somente_leitura(sddl or "")))
    return saida


def estado_protecao(raiz: Path) -> str:
    """'ativa', 'parcial', 'inativa' ou 'indisponível'."""
    if os.name != "nt":
        return "indisponível"
    try:
        detalhes = detalhes_protecao(raiz)
    except (ErroProtecao, OSError):
        return "parcial"
    if not detalhes:
        return "inativa"
    protegidos = sum(1 for _, _, ok in detalhes if ok)
    if protegidos == len(detalhes):
        return "ativa"
    return "inativa" if protegidos == 0 else "parcial"


def criar_bloqueio_autorun(unidade: Path) -> str:
    """Cria uma PASTA chamada autorun.inf na raiz: assim nenhum vírus consegue criar o ARQUIVO autorun.inf."""
    alvo = Path(unidade) / "autorun.inf"
    if alvo.is_dir() and not _eh_link(alvo):
        return "Bloqueio de autorun já existe."
    if alvo.exists() or _eh_link(alvo):
        raise ErroProtecao("já existe um ARQUIVO autorun.inf na raiz do HD (suspeito). "
                           "Confira e apague-o antes de proteger.")
    try:
        alvo.mkdir()
    except OSError as e:
        raise ErroProtecao(f"não foi possível criar o bloqueio de autorun: {e}") from None
    if os.name == "nt":
        _definir_atributos(alvo, FILE_ATTRIBUTE_READONLY | FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM)
    return "Bloqueio de autorun criado na raiz do HD."


def verificar_raiz_da_unidade(raiz_nomad: Path, nomes_do_nomad: set[str]) -> list[Alerta]:
    """Procura itens estranhos na raiz do HD (atalhos, executáveis, autorun.inf, ocultos).

    Só faz sentido quando o Nomad está num HD separado do Windows.
    """
    raiz_nomad = Path(raiz_nomad).resolve()
    if os.name != "nt" or esta_no_disco_do_sistema(raiz_nomad):
        return []
    unidade = Path(raiz_nomad.anchor)
    if eh_raiz_de_unidade(raiz_nomad):
        conhecidos = {n.casefold() for n in nomes_do_nomad} | set(PASTAS_DE_DADOS) | set(PASTAS_GRAVAVEIS)
    else:
        conhecidos = {raiz_nomad.name.casefold()}
    itens: list[tuple[str, bool, int]] = []
    try:
        with os.scandir(unidade) as it:
            for e in it:
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                itens.append((e.name, stat.S_ISDIR(st.st_mode), getattr(st, "st_file_attributes", 0)))
    except OSError:
        return []
    return analisar_itens_da_raiz(itens, conhecidos)
