"""Nomad — assistente portátil de segurança e gerenciamento de arquivos.

Created by: brunovrl08
"""
import os as _os
import sys as _sys

NOME = "Nomad"      # nome da versão (cópias alteradas podem ter outro nome; quem diz "oficial" é a assinatura)
VERSAO = "8.3"

# Bibliotecas que vão junto com o Nomad (nomad/_libs, ver LEIA-ME.txt): o psutil e o CustomTkinter
# (com darkdetect e packaging), só no Windows.
# Entram no FIM do sys.path (a biblioteca padrão do Python sempre vem antes) e estão no manifesto,
# então são conferidas na verificação de integridade como todo o resto do Nomad.
_LIBS = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "_libs")
if _os.name == "nt" and _os.path.isdir(_LIBS) and _LIBS not in _sys.path:
    _sys.path.append(_LIBS)
