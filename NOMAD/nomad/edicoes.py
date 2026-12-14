"""
As três edições do Nomad, escolhidas no menu de abertura:

  Nomad    versão normal (IA da versão Normal)      cor: azul    (código "p"; antes "nomad-P"; azul da logo desde a 8.0)
  nomad-L  versão leve (IA da versão Lite)          cor: verde
  nomad-0  sem IA (Modo de Emergência)              cor: vermelho

Quando a IA não pode rodar (PC fraco, modelo ausente, falha ao carregar), o
Nomad e o nomad-L viram nomad-0.
O porteiro, a quarentena, os logs e a autoproteção são IDÊNTICOS nas três.
(O nomad-D, de desenvolvedor, foi retirado na versão 7.9.)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import terminal
from .idioma import T, sim

EDICOES = ("p", "l", "0")


@dataclass(frozen=True)
class Edicao:
    codigo: str
    nome: str
    cor: str
    versao_ia: str | None          # versão da IA forçada ("normal"/"lite") ou None = automática

    @property
    def prompt(self) -> str:
        return "nomad> " if self.codigo == "p" else f"{self.nome}> "

    def descricao(self) -> str:
        return {
            "p": T("versão normal", "standard version"),
            "l": T("versão leve, para PCs mais fracos", "light version, for weaker PCs"),
            "0": T("sem IA (Modo de Emergência)", "no AI (Emergency Mode)"),
        }[self.codigo]


POR_CODIGO = {
    "p": Edicao("p", "Nomad", "azul", "normal"),
    "l": Edicao("l", "nomad-L", "verde", "lite"),
    "0": Edicao("0", "nomad-0", "vermelho", "emergencia"),
}


def recomendada(versao_recomendada: str) -> str:
    """Edição pública recomendada para o hardware do PC."""
    return {"normal": "p", "lite": "l"}.get(versao_recomendada, "0")


def menu(versao_recomendada: str, motivo: str, perguntar: Callable[[str], str], mostrar: Callable[[str], None],
         alternar_idioma: Callable[[], None]) -> str | None:
    """Mostra o menu de abertura e devolve "p", "l" ou "0" (None = o usuário desistiu)."""
    rec = recomendada(versao_recomendada)
    opcoes = {n: c for n, c in (("1", "p"), ("2", "l"), ("0", "0"))}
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
        from . import ponte
        e_rec = POR_CODIGO[rec]
        ponte.descrever(T("Escolha a edição", "Choose the edition"), [
            T(f"Recomendada para este PC: {e_rec.nome}", f"Recommended for this PC: {e_rec.nome}")
            + (f" ({motivo})" if motivo else ""),
            T("Nomad: IA completa  ·  nomad-L: IA leve  ·  nomad-0: sem IA",
              "Nomad: full AI  ·  nomad-L: light AI  ·  nomad-0: no AI"),
            T("Dá para trocar depois em Ajustes.", "You can change it later in Settings.")])
        try:
            resposta = perguntar(T(f"Escolha (Enter = {padrao}): ", f"Choose (Enter = {padrao}): ")).strip().lower()
        except (EOFError, KeyboardInterrupt):
            return None
        if resposta in ("i", "idioma", "language"):
            alternar_idioma()
            continue
        resposta = resposta or padrao
        codigo = opcoes.get(resposta) or {"nomad": "p", "p": "p", "l": "l"}.get(resposta.removeprefix("nomad-"))
        if codigo is None:
            numeros = ", ".join(n for n in opcoes if n != "0")
            mostrar(terminal.cor(T(f"Opção inválida. Digite {numeros} ou 0.", f"Invalid option. Type {numeros} or 0."),
                                 "amarelo"))
            continue
        if codigo == "p" and versao_recomendada != "normal":
            mostrar(terminal.cor(T(f"Este PC está abaixo do recomendado para o Nomad ({motivo}). "
                                   "A IA pode ficar lenta ou não abrir.",
                                   f"This PC is below what Nomad recommends ({motivo}). "
                                   "The AI may be slow or fail to open."), "amarelo"))
            try:
                if not sim(perguntar(T("Usar o Nomad mesmo assim? [S/N] ", "Use Nomad anyway? [Y/N] "))):
                    continue
            except (EOFError, KeyboardInterrupt):
                return None
        return codigo
