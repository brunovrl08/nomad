"""
Chave PÚBLICA do autor do Nomad (Ed25519).

Vai nas duas distribuições. Ela só CONFERE:
- se um pacote de atualização (.nomad) foi assinado pelo GitHub do autor;
- se o manifesto do Nomad tem a assinatura do autor sobre o código.

Não serve para assinar. A chave secreta correspondente existe só como secret
do ambiente "assinatura" no GitHub (ver PUBLICAR.md).

PROVISÓRIA: este valor ainda não é a chave do autor (a parte secreta dela foi
descartada no momento em que foi gerada). Até ser trocado pela chave pública
do gerar_chave.py, nenhum pacote é aceito como oficial.
"""
from __future__ import annotations

CHAVE_PUBLICA_PACOTES = bytes.fromhex("0a4ac8dd5ea0679b6e11d32bb99dfabd5d598d82619b09e4f5f01129992cb2f2")
