"""
Gera a chave de assinatura do Nomad. Rode UMA vez, no seu PC:

    python gerar_chave.py

Mostra na tela, e não grava em lugar nenhum:
- a chave SECRETA: cole no GitHub, no ambiente "assinatura", como o secret
  NOMAD_CHAVE_ASSINATURA. Depois feche a janela. Ela não aparece de novo;
- a chave PÚBLICA: vai para NOMAD/nomad/chave_publica.py. Não é segredo.

Quem tiver a chave secreta consegue criar versões que o Nomad aceita como
OFICIAIS. Por isso ela existe só como secret do GitHub, liberado apenas depois
da sua aprovação, e nunca num arquivo, num e-mail ou num print.

Se você gerar outra chave, a anterior deixa de valer: as cópias já instaladas
só aceitam atualizações assinadas com a chave que está no código delas.
"""
from __future__ import annotations

import secrets
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent / "NOMAD"))

from nomad import ed25519  # noqa: E402


def main() -> int:
    semente = secrets.token_bytes(32)
    publica = ed25519.chave_publica(semente)
    assinatura = ed25519.assinar(semente, b"teste")
    if not ed25519.conferir(publica, b"teste", assinatura):
        print("ERRO: a chave gerada não passou no teste. Nada foi feito.")
        return 1
    print()
    print("CHAVE SECRETA (cole no GitHub como NOMAD_CHAVE_ASSINATURA, no ambiente 'assinatura'):")
    print()
    print("    " + semente.hex())
    print()
    print("CHAVE PÚBLICA (mande para quem está montando o Nomad, ou cole em NOMAD/nomad/chave_publica.py):")
    print()
    print("    " + publica.hex())
    print()
    print("Nada foi gravado. Depois de colar a secreta no GitHub, feche esta janela.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
