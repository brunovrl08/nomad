"""
Consentimento do dono do computador.

Toda vez que o Nomad inicia, ele avisa o que vai fazer e pede confirmação:
- na PRIMEIRA vez em um PC: aviso completo e é preciso digitar CONCORDO;
- nas vezes seguintes: aviso curto e [S/N].

Cada resposta (aceite ou recusa) fica registrada em pcs/<id>/consentimentos.jsonl.
"""
from __future__ import annotations

import getpass
import json
from datetime import datetime
from pathlib import Path
from typing import Callable

from .identificacao import InfoPC
from .idioma import T, sim

PALAVRA_CONSENTIMENTO = "CONCORDO"
PALAVRA_CONSENTIMENTO_EN = "I AGREE"
TAMANHO_MAXIMO_REGISTRO = 5 * 1024 * 1024

TEXTO_COMPLETO = """\
AVISO DE ACESSO — leia antes de continuar

O Nomad é um assistente de segurança que {onde_pt}.
Para funcionar neste computador, ele vai:

  • LER arquivos, processos, programas instalados e configurações do Windows;
  • PROPOR ações (apagar, mover, colocar em quarentena, encerrar programas,
    corrigir configurações) que SÓ acontecem depois que você digitar "sim";
  • GUARDAR um registro de tudo que fizer (logs e relatórios) {guarda_pt},
    numa pasta separada para este computador.

Ele não envia nada para a internet sem perguntar antes e nunca envia
arquivos ao VirusTotal sem sua autorização explícita.

Use o Nomad apenas em computadores que são seus ou cujo dono autorizou.
"""

TEXTO_COMPLETO_EN = """\
ACCESS NOTICE — read before continuing

Nomad is a security assistant that {onde_en}.
To work on this computer, it will:

  • READ files, processes, installed programs and Windows settings;
  • PROPOSE actions (delete, move, quarantine, close programs, fix
    settings) that ONLY happen after you type "yes";
  • KEEP a record of everything it does (logs and reports) {guarda_en},
    in a separate folder for this computer.

It sends nothing to the internet without asking first and never sends
files to VirusTotal without your explicit permission.

Only use Nomad on computers you own or whose owner has authorized it.
"""

TEXTO_CURTO_EN = ("Nomad will read files and settings on this computer and will only make "
                  "changes with your confirmation.")

TEXTO_CURTO = ("O Nomad vai ler arquivos e configurações deste computador e só fará "
               "alterações com a sua confirmação.")


def _usuario() -> str:
    try:
        return getpass.getuser()[:64]
    except Exception:  # noqa: BLE001
        return "desconhecido"


def ja_aceitou_antes(registro: Path) -> bool:
    try:
        if registro.is_symlink() or registro.stat().st_size > TAMANHO_MAXIMO_REGISTRO:
            return False
        linhas = registro.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return False
    for linha in linhas:
        try:
            item = json.loads(linha)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("aceitou") is True:
            return True
    return False


def _registrar(registro: Path, tipo: str, aceitou: bool) -> None:
    item = {
        "data": datetime.now().astimezone().isoformat(timespec="seconds"),
        "usuario_windows": _usuario(),
        "tipo": tipo,
        "aceitou": aceitou,
    }
    try:
        if registro.is_symlink():
            return
        with open(registro, "a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
    except OSError:
        pass   # registrar é importante, mas não pode impedir o dono de recusar


def texto_completo(instalado: bool) -> str:
    """O aviso completo, com o lugar certo: app instalado no PC ou HD externo."""
    if instalado:
        partes = {"onde_pt": "está instalado neste computador", "guarda_pt": "na pasta do Nomad",
                  "onde_en": "is installed on this computer", "guarda_en": "in the Nomad folder"}
    else:
        partes = {"onde_pt": "roda a partir deste HD externo", "guarda_pt": "no próprio HD",
                  "onde_en": "runs from this external drive", "guarda_en": "on the drive itself"}
    return T(TEXTO_COMPLETO, TEXTO_COMPLETO_EN).format(**partes)


def pedir_consentimento(pc: InfoPC, perguntar: Callable[[str], str], mostrar: Callable[[str], None],
                        instalado: bool = False) -> bool:
    registro = pc.pasta / "consentimentos.jsonl"
    try:
        from . import ponte
        if ja_aceitou_antes(registro):
            ponte.descrever(T("Continuar neste PC?", "Continue on this PC?"),
                            [T("O Nomad vai ler arquivos, processos e configurações deste computador.",
                               "Nomad will read files, processes and settings on this computer."),
                             T("Nada é alterado sem você confirmar.", "Nothing is changed without your confirmation.")])
            mostrar(T(TEXTO_CURTO, TEXTO_CURTO_EN))
            resposta = perguntar(T("Continuar? [S/N] ", "Continue? [Y/N] "))
            aceitou = sim(resposta)
            tipo = "curto"
        else:
            ponte.descrever(T("Aviso de acesso", "Access notice"), [
                T("O Nomad vai LER arquivos, processos, programas e configurações deste computador.",
                  "Nomad will READ files, processes, programs and settings on this computer."),
                T("Ele só PROPÕE ações: nada é apagado, movido ou encerrado sem você confirmar.",
                  "It only PROPOSES actions: nothing is deleted, moved or stopped without your confirmation."),
                T("Ele não envia nada para a internet sem perguntar.", "It sends nothing to the internet without asking."),
                T(f"Use só em computadores seus ou com autorização do dono. Para continuar, digite "
                  f"{PALAVRA_CONSENTIMENTO}.", f"Only use it on your own computers or with the owner's permission. "
                  f"To continue, type {PALAVRA_CONSENTIMENTO_EN}.")])
            mostrar(texto_completo(instalado))
            resposta = perguntar(T(f"Para continuar, o dono do computador deve digitar {PALAVRA_CONSENTIMENTO}: ",
                                   f"To continue, the computer owner must type {PALAVRA_CONSENTIMENTO_EN}: "))
            aceitou = resposta.strip().upper() in (PALAVRA_CONSENTIMENTO, PALAVRA_CONSENTIMENTO_EN)
            tipo = "completo"
    except (EOFError, KeyboardInterrupt):
        aceitou, tipo = False, "interrompido"
    _registrar(registro, tipo, aceitou)
    return aceitou
