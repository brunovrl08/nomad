"""
As três edições do Nomad, escolhidas no menu de abertura:

  nomad-P  versão normal e pública (IA da versão Normal)      cor: ciano
  nomad-L  versão leve e pública (IA da versão Lite)          cor: verde
  nomad-D  desenvolvedor (só na distribuição de desenvolvedor) cor: magenta
           (IA: a melhor que o PC aguentar)
  nomad-0  sem IA (Modo de Emergência)                         cor: vermelho

Os comandos de manutenção (assinar manifesto sem assinatura oficial, proteger,
destravar, instalar versão não oficial) SÓ existem no nomad-D: nas outras
edições eles nem aparecem. Não há senha.

Quando a IA não pode rodar (PC fraco, modelo ausente, falha ao carregar), o
nomad-P e o nomad-L viram nomad-0. O nomad-D continua nomad-D, em vermelho,
para não perder os comandos de manutenção.
O porteiro, a quarentena, os logs e a autoproteção são IDÊNTICOS nas três.

O nomad-D só existe na distribuição de desenvolvedor (distribuicao.py). No app
público, o menu mostra apenas P, L e 0.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import distribuicao, terminal
from .idioma import T, sim

EDICOES = ("p", "l", "d", "0")


@dataclass(frozen=True)
class Edicao:
    codigo: str
    nome: str
    cor: str
    versao_ia: str | None          # versão da IA forçada ("normal"/"lite") ou None = automática

    @property
    def prompt(self) -> str:
        return f"{self.nome}> "

    @property
    def desenvolvedor(self) -> bool:
        return self.codigo == "d"

    def descricao(self) -> str:
        return {
            "p": T("versão normal", "standard version"),
            "l": T("versão leve, para PCs mais fracos", "light version, for weaker PCs"),
            "d": T("desenvolvedor", "developer"),
            "0": T("sem IA (Modo de Emergência)", "no AI (Emergency Mode)"),
        }[self.codigo]


POR_CODIGO = {
    "p": Edicao("p", "nomad-P", "ciano", "normal"),
    "l": Edicao("l", "nomad-L", "verde", "lite"),
    "d": Edicao("d", "nomad-D", "magenta", None),
    "0": Edicao("0", "nomad-0", "vermelho", "emergencia"),
}


def recomendada(versao_recomendada: str) -> str:
    """Edição pública recomendada para o hardware do PC."""
    return {"normal": "p", "lite": "l"}.get(versao_recomendada, "0")


def menu(versao_recomendada: str, motivo: str, perguntar: Callable[[str], str], mostrar: Callable[[str], None],
         liberar_desenvolvedor: Callable[[], bool], alternar_idioma: Callable[[], None]) -> str | None:
    """Mostra o menu de abertura e devolve "p", "l" ou "d" (None = o usuário desistiu)."""
    rec = recomendada(versao_recomendada)
    disponiveis = distribuicao.edicoes_disponiveis()
    opcoes = {n: c for n, c in (("1", "p"), ("2", "l"), ("3", "d"), ("0", "0")) if c in disponiveis}
    padrao = {"p": "1", "l": "2", "0": "0"}[rec]
    while True:
        mostrar("")
        mostrar(terminal.estilo(T("ESCOLHA O NOMAD", "CHOOSE YOUR NOMAD"), "negrito"))
        for numero, codigo in opcoes.items():
            e = POR_CODIGO[codigo]
            extra = T("  (recomendada para este PC)", "  (recommended for this PC)") if codigo == rec else ""
            mostrar(f"  [{numero}] " + terminal.cor(f"{e.nome:<8}", e.cor) + f" {e.descricao()}"
                    + terminal.cor(extra, "cinza"))
        mostrar("  [I] " + T("Idioma: Português  (digite I para English)", "Language: English  (type I for Português)"))
        if versao_recomendada == "emergencia":
            mostrar(terminal.cor(T("Este PC não consegue rodar a IA: o Nomad vai abrir no Modo de Emergência.",
                                   "This PC cannot run the AI: Nomad will open in Emergency Mode."), "amarelo"))
        try:
            resposta = perguntar(T(f"Escolha (Enter = {padrao}): ", f"Choose (Enter = {padrao}): ")).strip().lower()
        except (EOFError, KeyboardInterrupt):
            return None
        if resposta in ("i", "idioma", "language"):
            alternar_idioma()
            continue
        resposta = resposta or padrao
        codigo = opcoes.get(resposta) or {c: c for c in disponiveis if c != "0"}.get(resposta.removeprefix("nomad-"))
        if codigo is None:
            numeros = ", ".join(n for n in opcoes if n != "0")
            mostrar(terminal.cor(T(f"Opção inválida. Digite {numeros} ou 0.", f"Invalid option. Type {numeros} or 0."),
                                 "amarelo"))
            continue
        if codigo == "p" and versao_recomendada != "normal":
            mostrar(terminal.cor(T(f"Este PC está abaixo do recomendado para o nomad-P ({motivo}). "
                                   "A IA pode ficar lenta ou não abrir.",
                                   f"This PC is below what nomad-P recommends ({motivo}). "
                                   "The AI may be slow or fail to open."), "amarelo"))
            try:
                if not sim(perguntar(T("Usar o nomad-P mesmo assim? [S/N] ", "Use nomad-P anyway? [Y/N] "))):
                    continue
            except (EOFError, KeyboardInterrupt):
                return None
        if codigo == "d" and not liberar_desenvolvedor():
            continue
        return codigo
