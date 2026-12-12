"""
Marca da distribuição do Nomad.

Desde a versão 7.9 só existe a distribuição PÚBLICA: Nomad, nomad-L e nomad-0.
O nomad-D, os comandos de desenvolvedor e a distribuição de desenvolvedor
foram retirados. Quem quiser alterar o Nomad usa o código-fonte do GitHub e o
construir.py, e o resultado é sempre uma versão NÃO OFICIAL: só o GitHub do
autor, com a aprovação dele, assina versões oficiais (assinar.py).

A linha abaixo continua existindo porque o assinar.py (no GitHub Actions) e
versões antigas do Nomad conferem por ela que um pacote é a versão pública.
Não mude o formato dela.
"""
from __future__ import annotations

DESENVOLVEDOR = False
