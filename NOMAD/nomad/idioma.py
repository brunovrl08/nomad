"""
Idioma da interface do Nomad: português (padrão) ou inglês.

Uso no código:  T("Texto em português", "Text in English")
O idioma vale para a sessão inteira; a escolha fica guardada por PC em
preferencias.json (comando /idioma). A IA recebe no prompt a instrução de
responder no idioma escolhido.
"""
from __future__ import annotations

IDIOMAS = ("pt", "en")
NOMES = {"pt": "Português", "en": "English"}

_atual = "pt"


def definir(idioma: str | None) -> str:
    global _atual
    _atual = idioma if idioma in IDIOMAS else "pt"
    return _atual


def atual() -> str:
    return _atual


def ingles() -> bool:
    return _atual == "en"


def T(pt: str, en: str) -> str:
    """Escolhe o texto do idioma atual."""
    return en if _atual == "en" else pt


def sim(resposta: str) -> bool:
    """Respostas afirmativas aceitas nos dois idiomas."""
    return resposta.strip().casefold() in ("s", "sim", "y", "yes")
