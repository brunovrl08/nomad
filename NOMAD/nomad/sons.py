"""
Sons do Windows para avisar o usuário.

- "pergunta": o Nomad está esperando uma resposta (confirmação, escolha, "sim").
  Som de Exclamação do Windows.
- "fim": uma tarefa terminou (resposta da IA, atualização, desfazer...).
  Som de Notificação do Windows.

Usa os sons configurados no próprio Windows (Painel de Controle > Som > Sons),
então respeita o volume e o esquema de sons do PC. Nada é instalado.
Desligado por padrão: só a inicialização real do Nomad liga (os testes ficam
em silêncio). O usuário liga e desliga com /som; a escolha fica salva por PC.
Tocar um som nunca pode atrapalhar o Nomad: qualquer erro é ignorado.
"""
from __future__ import annotations

import os
from typing import Callable

# Apelidos de eventos do Windows, em ordem de preferência (o primeiro que existir toca).
SONS: dict[str, tuple[str, ...]] = {
    "pergunta": ("SystemExclamation", "SystemQuestion", "SystemDefault"),
    "fim": ("Notification.Default", "SystemAsterisk", "SystemDefault"),
}
DURACAO_MINIMA_FIM = 2.0          # segundos: tarefas mais rápidas que isso não tocam o som de fim

_ligado = False
_tocador: Callable[[str], bool] | None = None      # substituível nos testes


def _tocar_windows(apelido: str) -> bool:
    import winsound
    try:
        winsound.PlaySound(apelido, winsound.SND_ALIAS | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        return True
    except RuntimeError:          # esse evento não tem som configurado neste PC
        return False


def ligar(valor: bool) -> None:
    global _ligado
    _ligado = bool(valor)


def ligado() -> bool:
    return _ligado


def tocar(tipo: str) -> None:
    if not _ligado or tipo not in SONS:
        return
    tocador = _tocador or (_tocar_windows if os.name == "nt" else None)
    if tocador is None:
        return
    for apelido in SONS[tipo]:
        try:
            if tocador(apelido):
                return
        except Exception:  # noqa: BLE001 - som é enfeite, nunca derruba o Nomad
            return
