"""
Carregamento do regras.json.

O regras.json é editável pelo dono, mas só consegue deixar o Nomad MAIS
restrito: os níveis do código são sempre o piso. Se o arquivo estiver
inválido, o Nomad não inicia (usar o padrão em silêncio poderia anular uma
restrição que o dono criou de propósito).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from .catalogo import CATALOGO, Nivel
from .zonas import ZONAS_EXTRAS_PERMITIDAS, Zona

LIMIAR_PADRAO = 20
LIMIAR_MAXIMO = 100     # acima disso o "modo em massa" perderia o sentido


class ErroRegras(Exception):
    """regras.json inválido. O Nomad não deve iniciar."""


@dataclass(frozen=True)
class Regras:
    limiar_acao_em_massa: int = LIMIAR_PADRAO
    niveis_minimos: Mapping[str, Nivel] = field(default_factory=lambda: MappingProxyType({}))
    zonas_extras: tuple[tuple[str, Zona], ...] = ()
    processos_protegidos_extras: frozenset[str] = frozenset()

    def nivel_minimo(self, acao: str) -> Nivel:
        return self.niveis_minimos.get(acao, Nivel.LIVRE)


_CHAVES = {"versao", "limiar_acao_em_massa", "niveis_minimos", "zonas_extras",
           "processos_protegidos_extras"}
_NOME_EXE = re.compile(r"^[^\\/:*?\"<>|]{1,200}\.exe$", re.IGNORECASE)


def regras_de_dict(dados: object) -> Regras:
    if not isinstance(dados, dict):
        raise ErroRegras("o regras.json precisa ser um objeto JSON")
    desconhecidas = {k for k in dados if not k.startswith("_")} - _CHAVES
    if desconhecidas:
        raise ErroRegras(f"chaves desconhecidas no regras.json: {sorted(desconhecidas)}")
    if dados.get("versao", 1) != 1:
        raise ErroRegras("versão do regras.json não suportada")

    limiar = dados.get("limiar_acao_em_massa", LIMIAR_PADRAO)
    if type(limiar) is not int or not 1 <= limiar <= LIMIAR_MAXIMO:
        raise ErroRegras(f"limiar_acao_em_massa precisa ser um número inteiro de 1 a {LIMIAR_MAXIMO}")

    niveis: dict[str, Nivel] = {}
    brutos = dados.get("niveis_minimos", {})
    if not isinstance(brutos, dict):
        raise ErroRegras("niveis_minimos precisa ser um objeto")
    for acao, valor in brutos.items():
        if acao.startswith("_"):
            continue
        if acao not in CATALOGO:
            raise ErroRegras(f"niveis_minimos: ação desconhecida '{acao}' (erro de digitação?)")
        if not isinstance(valor, str) or valor.upper() not in Nivel.__members__:
            raise ErroRegras(f"niveis_minimos['{acao}']: use LIVRE, CONFIRMACAO ou BLOQUEADO")
        niveis[acao] = Nivel[valor.upper()]

    extras: list[tuple[str, Zona]] = []
    lista = dados.get("zonas_extras", [])
    if not isinstance(lista, list):
        raise ErroRegras("zonas_extras precisa ser uma lista")
    for item in lista:
        if not isinstance(item, dict) or set(item) != {"caminho", "zona"}:
            raise ErroRegras("cada item de zonas_extras precisa ter só 'caminho' e 'zona'")
        if not isinstance(item["caminho"], str) or not item["caminho"].strip():
            raise ErroRegras("zonas_extras: caminho inválido")
        try:
            zona = Zona(item["zona"])
        except ValueError:
            raise ErroRegras(f"zonas_extras: zona desconhecida '{item['zona']}'") from None
        if zona not in ZONAS_EXTRAS_PERMITIDAS:
            raise ErroRegras(f"zonas_extras: a zona '{zona.value}' não pode ser usada aqui "
                             f"(permitidas: critico, programas, outro_usuario)")
        extras.append((item["caminho"], zona))

    protegidos = dados.get("processos_protegidos_extras", [])
    if not isinstance(protegidos, list) or not all(isinstance(p, str) and _NOME_EXE.match(p)
                                                   for p in protegidos):
        raise ErroRegras("processos_protegidos_extras precisa ser uma lista de nomes .exe")

    return Regras(
        limiar_acao_em_massa=limiar,
        niveis_minimos=MappingProxyType(niveis),
        zonas_extras=tuple(extras),
        processos_protegidos_extras=frozenset(p.casefold() for p in protegidos),
    )


def carregar_regras(caminho: Path) -> Regras:
    try:
        texto = Path(caminho).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ErroRegras(f"regras.json não encontrado em {caminho}") from None
    except OSError as e:
        raise ErroRegras(f"não foi possível ler o regras.json: {e}") from None
    try:
        dados = json.loads(texto)
    except json.JSONDecodeError as e:
        raise ErroRegras(f"regras.json com erro de sintaxe (linha {e.lineno}): {e.msg}") from None
    return regras_de_dict(dados)
