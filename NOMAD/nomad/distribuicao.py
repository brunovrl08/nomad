"""
Qual distribuição do Nomad é esta: a PÚBLICA (o app que qualquer pessoa
instala) ou a de DESENVOLVEDOR.

O código-fonte é um só. O construir.py (fora desta pasta) gera as duas:

  pública:        DESENVOLVEDOR = False e sem os testes. Edições P, L e 0.
                  Sem /assinar_manifesto, /proteger e /destravar.
  desenvolvedor:  DESENVOLVEDOR = True. Tudo, inclusive o nomad-D e os
                  comandos de manutenção.

Não existe senha: nenhum comando do Nomad cria uma versão oficial. Isso só o
GitHub do autor faz, com a aprovação dele (assinar.py). Quem altera o Nomad
pela distribuição de desenvolvedor gera sempre uma versão NÃO OFICIAL.

Esta linha é reescrita pelo construir.py e lida pelo inicio.py antes de
qualquer código rodar. Não mude o formato dela.
"""
from __future__ import annotations

DESENVOLVEDOR = True

LINHA_DESENVOLVEDOR = "DESENVOLVEDOR = True"

# Comandos de manutenção: só existem na distribuição de desenvolvedor, e só no nomad-D.
COMANDOS_DE_MANUTENCAO = frozenset({"/assinar_manifesto", "/proteger", "/destravar"})


def edicoes_disponiveis() -> tuple[str, ...]:
    return ("p", "l", "d", "0") if DESENVOLVEDOR else ("p", "l", "0")
