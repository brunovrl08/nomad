"""
Onde o Nomad está rodando: INSTALADO (app no PC) ou PORTÁTIL (HD externo).

  instalado: existe o arquivo instalacao.json na raiz do Nomad (ao lado da
             pasta nomad/). Quem cria é o instalador. Pasta típica:
             %LOCALAPPDATA%\\Nomad.
  portátil:  sem esse arquivo. É o Nomad no HD, como nas versões antigas.

O que muda entre os dois:
- Só no portátil: permissões NTFS (/proteger, /destravar), bloqueio de
  autorun e inspeção da raiz da unidade. Numa pasta do usuário nada disso
  faz sentido; a proteção vem do manifesto de hashes e da assinatura.
- Todo o resto (porteiro, quarentena, logs, integridade) é idêntico.

O instalacao.json fica fora do manifesto (muda a cada atualização). No HD
protegido, a raiz é somente leitura, então um vírus não consegue criar esse
arquivo para desligar a proteção do HD.
"""
from __future__ import annotations

import json
from pathlib import Path

ARQUIVO_INSTALACAO = "instalacao.json"
TAMANHO_MAXIMO = 64 * 1024

INSTALADO = "instalado"
PORTATIL = "portatil"


def caminho_instalacao(raiz: Path) -> Path:
    return Path(raiz) / ARQUIVO_INSTALACAO


def modo(raiz: Path) -> str:
    p = caminho_instalacao(raiz)
    try:
        if p.is_symlink() or not p.is_file():
            return PORTATIL
    except OSError:
        return PORTATIL
    return INSTALADO


def instalado(raiz: Path) -> bool:
    return modo(raiz) == INSTALADO


def portatil(raiz: Path) -> bool:
    return modo(raiz) == PORTATIL


def ler_instalacao(raiz: Path) -> dict:
    """Dados gravados pelo instalador (versão instalada, fonte de atualização...). {} se ilegível."""
    p = caminho_instalacao(raiz)
    try:
        if p.is_symlink() or p.stat().st_size > TAMANHO_MAXIMO:
            return {}
        dados = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return dados if isinstance(dados, dict) else {}


def descricao(raiz: Path) -> tuple[str, str]:
    """(português, inglês) para o /status."""
    if instalado(raiz):
        return "instalado neste PC", "installed on this PC"
    return "portátil (HD externo)", "portable (external drive)"
