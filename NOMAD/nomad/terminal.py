"""
Utilidades mínimas de terminal: UTF-8, cores ANSI e barra de progresso.

Na janela gráfica (janela.py), as cores ANSI continuam sendo usadas: a janela
as traduz para cores de verdade. E a barra de progresso vira uma barra da
janela pelo `observador_progresso`.
"""
from __future__ import annotations

import os
import sys
import time

_CORES = {"vermelho": "91", "amarelo": "93", "verde": "92", "ciano": "96", "azul": "94", "cinza": "90", "magenta": "95",
          "negrito": "1", "italico": "3"}
_ansi = False
# Na janela gráfica: recebe (rótulo, fração de 0 a 1) e, no fim, (rótulo, None).
observador_progresso = None


def ativar() -> bool:
    """Liga UTF-8 e cores no console. Devolve True se as cores funcionam."""
    global _ansi
    for fluxo in (sys.stdout, sys.stderr, sys.stdin):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.GetStdHandle.argtypes = [wintypes.DWORD]
            k.GetStdHandle.restype = wintypes.HANDLE
            k.SetConsoleOutputCP(65001)
            k.SetConsoleCP(65001)
            h = k.GetStdHandle(wintypes.DWORD(-11 & 0xFFFFFFFF))
            modo = wintypes.DWORD()
            if k.GetConsoleMode(h, ctypes.byref(modo)) and k.SetConsoleMode(h, modo.value | 0x0004):
                _ansi = True
        except (OSError, AttributeError):
            _ansi = False
    else:
        _ansi = bool(sys.stdout and sys.stdout.isatty())
    return _ansi


def forcar_cores() -> None:
    """Usado pela janela: as cores sempre saem como códigos ANSI, que ela traduz."""
    global _ansi
    _ansi = True


def ansi_ativo() -> bool:
    return _ansi


def cor(texto: str, nome: str) -> str:
    return f"\x1b[{_CORES[nome]}m{texto}\x1b[0m" if _ansi else texto


def estilo(texto: str, *nomes: str) -> str:
    """Combina cor e estilos, ex.: estilo("x", "negrito", "italico", "vermelho")."""
    if not _ansi:
        return texto
    return f"\x1b[{';'.join(_CORES[n] for n in nomes)}m{texto}\x1b[0m"


class BarraProgresso:
    def __init__(self, rotulo: str, largura: int = 24) -> None:
        self.rotulo, self.largura = rotulo, largura
        self._ultimo = 0.0
        self._ativa = False

    def _desenhar(self, fracao: float) -> None:
        self._ativa = True
        if observador_progresso is not None:          # janela gráfica: barra de verdade
            observador_progresso(self.rotulo, fracao)
            return
        cheio = int(fracao * self.largura)
        barra = "█" * cheio + "░" * (self.largura - cheio)
        sys.stdout.write(f"\r{self.rotulo} [{barra}] {fracao * 100:3.0f}%")
        sys.stdout.flush()

    def __call__(self, feito: int, total: int) -> None:
        if observador_progresso is None and not (sys.stdout and sys.stdout.isatty()):   # saída redirecionada: sem barra
            return
        agora = time.monotonic()
        if agora - self._ultimo < 0.1 and feito < total:
            return
        self._ultimo = agora
        self._desenhar(1.0 if total <= 0 else min(1.0, feito / total))

    def fim(self) -> None:
        """Fecha a barra (em 100%: a tarefa terminou, mesmo que tenha pulado partes)."""
        if self._ativa:
            self._desenhar(1.0)
            if observador_progresso is not None:
                observador_progresso(self.rotulo, None)
                self._ativa = False
                return
            sys.stdout.write("\n")
            sys.stdout.flush()
            self._ativa = False
