"""
Fundo translúcido do aplicativo no Windows 11 (versão 8.0).

Programas como o Windhawk (mod "Translucent Windows") colocam o fundo de vidro
do Windows 11 (Mica ou Acrylic) em todas as janelas. O jeito padrão do
CustomTkinter de desenhar cantos arredondados (letras de uma fonte especial)
fica com "dentes" escuros por cima desse fundo. Por isso:

- o aplicativo olha se a janela dele ganhou esse fundo (DWMWA_SYSTEMBACKDROP_TYPE);
- se ganhou (ou se o usuário escolheu "ligado"; sem escolha, segue o Windows), desenha os cantos com círculos
  e deixa o fundo da janela preto puro, que o Windows mostra como vidro; os
  cartões continuam sólidos, para o texto ficar legível;
- com "desligado", o Nomad pede ao Windows para tirar o vidro da janela dele.

A escolha fica em config/aplicativo.json (comando /fundo, que só o usuário usa).
Tudo aqui é só aparência: nada muda no PC fora da própria janela do Nomad.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

OPCOES = ("ligado", "desligado")
ARQUIVO = "aplicativo.json"

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_SYSTEMBACKDROP_TYPE = 38
SEM_VIDRO, MICA, ACRYLIC = 1, 2, 3


# ----------------------------------------------------------- preferência --
def ler_preferencia(raiz: Path) -> str | None:
    """"ligado", "desligado" ou None (ainda não escolhido: segue o que o Windows fizer na janela)."""
    try:
        dados = json.loads((Path(raiz) / "config" / ARQUIVO).read_text(encoding="utf-8"))
        valor = dados.get("fundo") if isinstance(dados, dict) else None
    except (OSError, ValueError):
        valor = None
    return valor if valor in OPCOES else None


def gravar_preferencia(raiz: Path, valor: str) -> None:
    if valor not in OPCOES:
        raise ValueError(valor)
    pasta = Path(raiz) / "config"
    arquivo = pasta / ARQUIVO
    if pasta.is_symlink() or arquivo.is_symlink():
        raise OSError("a pasta config foi trocada por um link")
    pasta.mkdir(parents=True, exist_ok=True)
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
        if not isinstance(dados, dict):
            dados = {}
    except (OSError, ValueError):
        dados = {}
    dados["fundo"] = valor
    tmp = arquivo.with_name(ARQUIVO + ".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, arquivo)


def decidir(preferencia: str | None, vidro_detectado: bool) -> bool:
    """True = desenhar o aplicativo no modo translúcido."""
    if preferencia == "ligado":
        return True
    if preferencia == "desligado":
        return False
    return vidro_detectado                 # sem escolha: translúcido só se o Windows já pôs o vidro


# --------------------------------------------------------------- Windows --
def hwnd_da_janela(raiz) -> int | None:
    """Identificador da janela de verdade (a moldura) de uma janela Tk."""
    try:
        return int(raiz.wm_frame(), 16)
    except Exception:  # noqa: BLE001
        return None


def _dwm():
    import ctypes
    return ctypes, ctypes.WinDLL("dwmapi")


def vidro_atual(hwnd: int | None) -> int | None:
    """Tipo de fundo que o Windows está usando na janela (0/1 = nenhum, 2 = Mica, 3 = Acrylic...)."""
    if os.name != "nt" or not hwnd:
        return None
    try:
        ctypes, dwm = _dwm()
        valor = ctypes.c_int(0)
        r = dwm.DwmGetWindowAttribute(ctypes.c_void_p(hwnd), DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(valor),
                                      ctypes.sizeof(valor))
        return valor.value if r == 0 else None
    except Exception:  # noqa: BLE001 — Windows 10 ou sem dwmapi: sem vidro
        return None


def _atributo(hwnd: int, atributo: int, valor: int) -> bool:
    try:
        ctypes, dwm = _dwm()
        v = ctypes.c_int(valor)
        return dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), atributo, ctypes.byref(v), ctypes.sizeof(v)) == 0
    except Exception:  # noqa: BLE001
        return False


def barra_escura(hwnd: int | None) -> None:
    """Barra de título escura, combinando com o tema do Nomad."""
    if os.name == "nt" and hwnd:
        _atributo(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, 1)


def ligar_vidro(hwnd: int | None) -> bool:
    """Pede o fundo de vidro (Mica) para a janela do Nomad. As partes pretas puras viram vidro."""
    if os.name != "nt" or not hwnd:
        return False
    try:
        ctypes, dwm = _dwm()

        class Margens(ctypes.Structure):
            _fields_ = [("esq", ctypes.c_int), ("dir", ctypes.c_int), ("cima", ctypes.c_int), ("baixo", ctypes.c_int)]
        dwm.DwmExtendFrameIntoClientArea(ctypes.c_void_p(hwnd), ctypes.byref(Margens(-1, -1, -1, -1)))
    except Exception:  # noqa: BLE001
        return False
    return _atributo(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, MICA)


def desligar_vidro(hwnd: int | None) -> bool:
    """Pede ao Windows para tirar o vidro da janela do Nomad (um programa externo pode recolocar)."""
    if os.name != "nt" or not hwnd:
        return False
    return _atributo(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, SEM_VIDRO)


# ------------------------------------------------- identidade no Windows --
ID_APLICATIVO = "brunovrl08.Nomad"                 # o mesmo dos atalhos do instalador (nomad.iss)
ID_ATUALIZADOR = "brunovrl08.Nomad.Atualizar"


def definir_identidade(identidade: str = ID_APLICATIVO) -> bool:
    """Diz ao Windows que esta janela é o Nomad (e não o Python): a barra de tarefas usa o ícone e o
    nome do atalho do Nomad e agrupa as janelas dele. Só muda o próprio processo do Nomad."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        return ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(identidade)) == 0
    except Exception:  # noqa: BLE001
        return False
