"""
Preferências do usuário em cada PC (pcs/<id>/preferencias.json).

Só valores de uma lista fechada são aceitos. O arquivo fica numa pasta que
qualquer programa do PC consegue gravar, então nada lido daqui é confiável:
valor estranho é ignorado e vale o padrão.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

NOME_ARQUIVO = "preferencias.json"
VALORES_PERMITIDOS: dict[str, tuple[str, ...]] = {
    "versao_forcada": ("normal", "lite", "emergencia"),
    "modo": ("leigo", "tecnico"),
    "idioma": ("pt", "en"),
    "som": ("ligado", "desligado"),
}
TAMANHO_MAXIMO = 64 * 1024


def _caminho(pasta_pc: Path) -> Path:
    return Path(pasta_pc) / NOME_ARQUIVO


def _ler_tudo(pasta_pc: Path) -> dict:
    p = _caminho(pasta_pc)
    try:
        if p.is_symlink() or p.stat().st_size > TAMANHO_MAXIMO:
            return {}
        dados = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def ler(pasta_pc: Path, chave: str) -> str | None:
    if chave not in VALORES_PERMITIDOS:
        raise KeyError(chave)
    valor = _ler_tudo(pasta_pc).get(chave)
    return valor if valor in VALORES_PERMITIDOS[chave] else None


def gravar(pasta_pc: Path, chave: str, valor: str | None) -> None:
    """valor=None apaga a preferência (volta ao padrão)."""
    if chave not in VALORES_PERMITIDOS:
        raise KeyError(chave)
    if valor is not None and valor not in VALORES_PERMITIDOS[chave]:
        raise ValueError(f"valor inválido para {chave}: {valor}")
    p = _caminho(pasta_pc)
    if p.is_symlink():
        raise OSError("preferencias.json foi trocado por um link")
    dados = {k: v for k, v in _ler_tudo(pasta_pc).items()
             if k in VALORES_PERMITIDOS and v in VALORES_PERMITIDOS[k]}
    if valor is None:
        dados.pop(chave, None)
    else:
        dados[chave] = valor
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)
