"""
Chave PÚBLICA do autor do Nomad (Ed25519).

Vai nas duas distribuições. Ela só CONFERE:
- se um pacote de atualização (.nomad) foi assinado pelo GitHub do autor;
- se o manifesto do Nomad tem a assinatura do autor sobre o código.

Não serve para assinar. A chave secreta correspondente existe só como secret
do ambiente "assinatura" no GitHub (ver PUBLICAR.md).

Gerada pelo gerar_chave.py em 12/12/2026. Se um dia for trocada, as cópias
já instaladas deixam de aceitar as atualizações assinadas com a chave nova.
"""
from __future__ import annotations

CHAVE_PUBLICA_PACOTES = bytes.fromhex("84b9fdf4f04343e3d3470e3bf9bd7791d9ffd28157be8778918139623904de4a")
