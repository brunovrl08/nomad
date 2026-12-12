"""
Tela de abertura do Nomad.

- Limpa a tela e mostra SOMENTE o banner (nada de painel de status).
- Uma cor por edição: nomad-P em ciano, nomad-L em verde, nomad-D em magenta
  e nomad-0 (sem IA) em vermelho. O nomad-D sem IA aparece em vermelho.
- Logo abaixo, "Created by: brunovrl08" em cinza, alinhado à direita,
  terminando na mesma coluna que o fim do banner.
- Se o console não suportar UTF-8/cores (ou for estreito demais), usa uma
  versão só com caracteres ASCII simples ( _ | / \\ ), mantendo o crédito.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Callable

from . import terminal
from .edicoes import POR_CODIGO

CREDITO = "Created by: brunovrl08"

# "NOMAD" (referência exata do documento do projeto, fonte ANSI Shadow).
BANNER_NORMAL = (
    "███╗   ██╗ ██████╗ ███╗   ███╗ █████╗ ██████╗",
    "████╗  ██║██╔═══██╗████╗ ████║██╔══██╗██╔══██╗",
    "██╔██╗ ██║██║   ██║██╔████╔██║███████║██║  ██║",
    "██║╚██╗██║██║   ██║██║╚██╔╝██║██╔══██║██║  ██║",
    "██║ ╚████║╚██████╔╝██║ ╚═╝ ██║██║  ██║██████╔╝",
    "╚═╝  ╚═══╝ ╚═════╝ ╚═╝     ╚═╝╚═╝  ╚═╝╚═════╝",
)
_TRACO = ("       ", "       ", "█████╗ ", "╚════╝ ", "       ", "       ")
_LETRAS = {
    "p": ("██████╗ ", "██╔══██╗", "██████╔╝", "██╔═══╝ ", "██║     ", "╚═╝     "),
    "l": ("██╗     ", "██║     ", "██║     ", "██║     ", "███████╗", "╚══════╝"),
    "d": ("██████╗ ", "██╔══██╗", "██║  ██║", "██║  ██║", "██████╔╝", "╚═════╝ "),
    "0": (" ██████╗ ", "██╔═████╗", "██║██╔██║", "████╔╝██║", "╚██████╔╝", " ╚═════╝ "),
}

ASCII_NORMAL = (
    " _   _  ___  __  __    _    ____",
    "| \\ | |/ _ \\|  \\/  |  / \\  |  _ \\",
    "|  \\| | | | | |\\/| | / _ \\ | | | |",
    "| |\\  | |_| | |  | |/ ___ \\| |_| |",
    "|_| \\_|\\___/|_|  |_/_/   \\_\\____/",
)
_TRACO_ASCII = ("     ", "     ", "_____", "_____", "     ")
_LETRAS_ASCII = {
    "p": (" ____  ", "|  _ \\ ", "| |_) |", "|  __/ ", "|_|    "),
    "l": (" _     ", "| |    ", "| |    ", "| |___ ", "|_____|"),
    "d": (" ____  ", "|  _ \\ ", "| | | |", "| |_| |", "|____/ "),
    "0": ("  ___  ", " / _ \\ ", "| | | |", "| |_| |", " \\___/ "),
}


def _montar(base: tuple[str, ...], traco: tuple[str, ...], letra: tuple[str, ...]) -> tuple[str, ...]:
    largura = max(len(l) for l in base)
    return tuple((b.ljust(largura) + t + l).rstrip() for b, t, l in zip(base, traco, letra))


BANNERS = {c: _montar(BANNER_NORMAL, _TRACO, _LETRAS[c]) for c in _LETRAS}
BANNERS_ASCII = {c: _montar(ASCII_NORMAL, _TRACO_ASCII, _LETRAS_ASCII[c]) for c in _LETRAS_ASCII}
BANNER_LITE = BANNERS["l"]          # igual à referência "NOMAD-L" do documento do projeto


# Algarismos na mesma fonte (ANSI Shadow), para a tela de inicialização "NOMAD 5.7".
_DIGITOS = {
    "0": (" ██████╗ ", "██╔═████╗", "██║██╔██║", "████╔╝██║", "╚██████╔╝", " ╚═════╝ "),
    "1": (" ██╗", "███║", "╚██║", " ██║", " ██║", " ╚═╝"),
    "2": ("██████╗ ", "╚════██╗", " █████╔╝", "██╔═══╝ ", "███████╗", "╚══════╝"),
    "3": ("██████╗ ", "╚════██╗", " █████╔╝", " ╚═══██╗", "██████╔╝", "╚═════╝ "),
    "4": ("██╗  ██╗", "██║  ██║", "███████║", "╚════██║", "     ██║", "     ╚═╝"),
    "5": ("███████╗", "██╔════╝", "███████╗", "╚════██║", "███████║", "╚══════╝"),
    "6": (" ██████╗ ", "██╔════╝ ", "███████╗ ", "██╔═══██╗", "╚██████╔╝", " ╚═════╝ "),
    "7": ("███████╗", "╚════██║", "    ██╔╝", "   ██╔╝ ", "   ██║  ", "   ╚═╝  "),
    "8": (" █████╗ ", "██╔══██╗", "╚█████╔╝", "██╔══██╗", "╚█████╔╝", " ╚════╝ "),
    "9": (" █████╗ ", "██╔══██╗", "╚██████║", " ╚═══██║", " █████╔╝", " ╚════╝ "),
    ".": ("   ", "   ", "   ", "   ", "██╗", "╚═╝"),
}


def _numero_da_versao(versao: str) -> str:
    """Só a parte numérica ("5.7"); o que vier depois (ex.: "-teste") não é desenhado."""
    numero = ""
    for c in versao:
        if c not in _DIGITOS:
            break
        numero += c
    return numero.rstrip(".")


def linhas_inicial(versao: str, unicode: bool) -> tuple[list[str], int]:
    """Tela de inicialização: NOMAD + a versão no mesmo estilo, e o crédito alinhado à direita."""
    numero = _numero_da_versao(versao)
    if unicode:
        largura_base = max(len(l) for l in BANNER_NORMAL)
        desenho = []
        for i, base in enumerate(BANNER_NORMAL):
            linha = base.ljust(largura_base) + "   "
            for c in numero:
                glifo = _DIGITOS[c]
                linha += glifo[i].ljust(max(len(g) for g in glifo))
            desenho.append(linha.rstrip())
    else:
        desenho = list(ASCII_NORMAL)
        desenho[-1] = desenho[-1] + (f"   {numero}" if numero else "")
    largura = max(len(l) for l in desenho)
    return [*desenho, CREDITO.rjust(largura)], largura


def mostrar_inicial(versao: str, saida: Callable[[str], None] = print, limpar: bool = True) -> None:
    """Mostrada assim que o Nomad abre (antes da verificação, do consentimento e do menu)."""
    unicode = suporta_unicode()
    linhas, largura = linhas_inicial(versao, unicode)
    if unicode and shutil.get_terminal_size((80, 24)).columns <= largura:
        linhas, largura = linhas_inicial(versao, False)
    if limpar:
        limpar_tela()
    for linha in linhas[:-1]:
        saida(terminal.estilo(linha, "negrito"))
    saida(terminal.cor(linhas[-1], "cinza"))
    saida("")


def prompt(edicao: str) -> str:
    return POR_CODIGO[edicao].prompt


def suporta_unicode() -> bool:
    if not terminal.ansi_ativo():
        return False
    try:
        "█╗═".encode(sys.stdout.encoding or "ascii")
    except (UnicodeEncodeError, LookupError):
        return False
    return True


def linhas_do_banner(edicao: str, unicode: bool) -> tuple[list[str], int]:
    """As linhas do banner + a linha do crédito, e a largura do banner."""
    desenho = BANNERS[edicao] if unicode else BANNERS_ASCII[edicao]
    largura = max(len(l) for l in desenho)
    credito = CREDITO.rjust(largura)
    return [*desenho, credito], largura


def limpar_tela() -> None:
    if terminal.ansi_ativo():
        sys.stdout.write("\x1b[2J\x1b[3J\x1b[H")
        sys.stdout.flush()
    elif os.name == "nt":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(32768)
            ctypes.WinDLL("kernel32").GetSystemDirectoryW(buf, 32768)
            subprocess.run([os.path.join(buf.value, "cmd.exe"), "/d", "/c", "cls"], check=False)
        except OSError:
            pass


def mostrar(edicao: str, emergencia: bool = False, saida: Callable[[str], None] = print,
            limpar: bool = True) -> None:
    unicode = suporta_unicode()
    linhas, largura = linhas_do_banner(edicao, unicode)
    if unicode and shutil.get_terminal_size((80, 24)).columns <= largura:
        linhas, largura = linhas_do_banner(edicao, False)        # console estreito demais
    if limpar:
        limpar_tela()
    cor = "vermelho" if emergencia else POR_CODIGO[edicao].cor
    for linha in linhas[:-1]:
        saida(terminal.cor(linha, cor))
    saida(terminal.cor(linhas[-1], "cinza"))
