# Testes do Nomad. Durante os testes, nenhum som do Windows toca (os testes de som trocam o tocador).
from nomad import sons as _sons

_sons._tocador = lambda _apelido: True
