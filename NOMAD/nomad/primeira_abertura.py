"""
Primeira abertura (Etapa C): baixa o que falta para a edição escolhida.

Depois do consentimento e da escolha da edição, se faltarem o motor de IA ou o
modelo dessa edição, o Nomad mostra o que vai baixar (tamanho e espaço livre)
e pergunta. É uma ação de rede, então sempre pede confirmação.

- Baixa só o necessário: o motor certo para este PC e o modelo da edição
  escolhida (o nomad-P usa o Normal; o nomad-L, o Lite).
- Recusou, cancelou ou falhou: o Nomad abre sem IA (nomad-0) e pergunta de
  novo na próxima abertura, no /versao ou com /baixar. O que já foi baixado
  fica guardado e o download continua de onde parou.
- Arquivos que você já tem (por exemplo, outro modelo da mesma versão listado
  no modelos.json) contam: nada é baixado de novo.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Callable

from . import baixador, edicoes, integridade, terminal, versoes
from .idioma import T, sim

MOTOR_POR_TIPO = {"cuda": "motor_cuda", "sem_cuda": "motor_sem_cuda", "pc_antigo": "motor_pc_antigo"}


def versao_da_edicao(sessao, codigo: str) -> str | None:
    ed = edicoes.POR_CODIGO[codigo]
    if codigo == "0":
        return None
    versao = sessao.escolha.recomendacao.versao if ed.desenvolvedor else ed.versao_ia
    return versao if versao in ("normal", "lite") else None


def itens_necessarios(sessao, codigo: str) -> list[baixador.Item]:
    """O que falta baixar para esta edição funcionar com IA (vazio = nada)."""
    versao = versao_da_edicao(sessao, codigo)
    if versao is None:
        return []
    lista = baixador.carregar_lista(sessao.raiz)
    raiz = Path(sessao.raiz)
    itens: list[baixador.Item] = []
    tipo = sessao.escolha.recomendacao.motor_tipo
    motor_rel = sessao.config.motores.get(tipo or "")
    item_motor = lista.get(MOTOR_POR_TIPO.get(tipo or "", ""))
    if motor_rel and not versoes._existe(raiz, motor_rel) and item_motor and item_motor.destino == motor_rel:
        itens.append(item_motor)
    ram = sessao.compat.hardware.ram_total_gb
    if versoes._primeiro(raiz, sessao.config.geral[versao], ram) is None:
        item_modelo = lista.get(f"modelo_{versao}")
        if item_modelo is not None:
            itens.append(item_modelo)
    return itens


class _BarraDownload(terminal.BarraProgresso):
    """No terminal, mostra também quanto já veio e quanto falta (na janela, a barra de verdade faz isso)."""

    def __init__(self, rotulo: str) -> None:
        super().__init__(rotulo)
        self._inicio = time.monotonic()
        self._base: int | None = None
        self._feito = self._total = 0

    def __call__(self, feito: int, total: int) -> None:
        if self._base is None:
            self._base = feito                       # o que já estava baixado não conta na velocidade
        self._feito, self._total = feito, total
        super().__call__(feito, total)

    def _desenhar(self, fracao: float) -> None:
        if terminal.observador_progresso is not None:
            return super()._desenhar(fracao)
        cheio = int(fracao * self.largura)
        texto = f"\r{self.rotulo} [{'█' * cheio}{'░' * (self.largura - cheio)}] {fracao * 100:3.0f}%"
        texto += f"  {baixador.mb(self._feito)} / {baixador.mb(self._total)}"
        decorrido = time.monotonic() - self._inicio
        veio = self._feito - (self._base or 0)
        if veio > 0 and decorrido > 2 and self._feito < self._total:
            restante = (self._total - self._feito) * decorrido / veio
            texto += T(" · faltam ~", " · ~") + _duracao(restante) + T("", " left")
        sys.stdout.write(texto + "   ")
        sys.stdout.flush()
        self._ativa = True


def _duracao(segundos: float) -> str:
    s = int(segundos)
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min"
    return f"{s // 3600} h {s % 3600 // 60:02d} min"


def oferecer(sessao, codigo: str, perguntar: Callable[[str], str], mostrar: Callable[[str], None],
             baixar=baixador.baixar) -> bool:
    """Pergunta e baixa o que falta. True se tudo o que faltava foi baixado e conferido."""
    c = terminal.cor
    try:
        itens = itens_necessarios(sessao, codigo)
    except baixador.ErroDownload as e:
        mostrar(c(T(f"Não foi possível preparar os downloads: {e}.", f"Could not prepare the downloads: {e}."),
                  "vermelho"))
        return False
    if not itens:
        return False
    ed = edicoes.POR_CODIGO[codigo]
    raiz = Path(sessao.raiz)
    mostrar("")
    mostrar(c(T(f"Para usar o {ed.nome} com IA, faltam:", f"To use {ed.nome} with AI, these are missing:"),
              "amarelo"))
    for item in itens:
        ja = min(baixador.ja_baixado(raiz, item), item.tamanho)
        extra = T(f"  (já baixado: {baixador.mb(ja)}; continua de onde parou)",
                  f"  (already downloaded: {baixador.mb(ja)}; resumes where it stopped)") if ja else ""
        mostrar(f"  • {_descricao(item)} · {baixador.mb(item.tamanho)}{extra}")
    total = sum(i.tamanho - min(baixador.ja_baixado(raiz, i), i.tamanho) for i in itens)
    livre = baixador.espaco_livre(raiz)
    mostrar(T(f"  Total a baixar: {baixador.mb(total)}", f"  Total to download: {baixador.mb(total)}")
            + (T(f" · espaço livre: {baixador.mb(livre)}", f" · free space: {baixador.mb(livre)}") if livre else ""))
    falta = baixador.falta_espaco(raiz, itens)
    if falta:
        mostrar(c(T(f"Não há espaço suficiente: libere pelo menos {baixador.mb(falta)} e tente de novo.",
                    f"Not enough space: free at least {baixador.mb(falta)} and try again."), "vermelho"))
        return False
    mostrar(c(T("Fontes oficiais: motor no GitHub (KoboldCpp) e modelo no Hugging Face. Cada arquivo é conferido "
                "pelo SHA-256 da lista oficial antes de ser usado.",
                "Official sources: engine on GitHub (KoboldCpp) and model on Hugging Face. Each file is checked "
                "against the SHA-256 of the official list before being used."), "cinza"))
    mostrar(c(T("O tempo depende da sua internet: a barra mostra quanto falta. Dá para cancelar e continuar depois.",
                "The time depends on your internet: the bar shows how much is left. You can cancel and resume "
                "later."), "cinza"))
    try:
        resposta = perguntar(c(T("Baixar agora pela internet? [S/N] ", "Download now over the internet? [Y/N] "),
                               "amarelo"))
    except (EOFError, KeyboardInterrupt):
        resposta = ""
    if not sim(resposta):
        mostrar(c(T("Tudo bem: nada foi baixado. O Nomad abre sem IA (nomad-0). Para baixar depois, use /baixar.",
                    "All right: nothing was downloaded. Nomad opens without AI (nomad-0). To download later, use "
                    "/baixar."), "amarelo"))
        _lembrar(sessao, T("a IA ainda não foi baixada: use /baixar quando quiser",
                           "the AI has not been downloaded yet: use /baixar when you want"))
        return False

    entradas: list[integridade.Entrada] = []
    ok = True
    for item in itens:
        barra = _BarraDownload(T("Baixando ", "Downloading ") + _descricao(item))
        try:
            entradas.append(baixar(raiz, item, barra))
            barra.fim()
            mostrar(c("✓ " + _descricao(item) + T(": baixado e conferido.", ": downloaded and checked."), "verde"))
        except KeyboardInterrupt:
            barra.fim()
            mostrar("")
            mostrar(c(T("Download pausado. O que já veio fica guardado: ele continua de onde parou com /baixar "
                        "ou na próxima abertura.",
                        "Download paused. What arrived is kept: it resumes where it stopped with /baixar or at "
                        "the next start."), "amarelo"))
            ok = False
            _lembrar(sessao, T("download pausado: use /baixar para continuar de onde parou",
                               "download paused: use /baixar to resume where it stopped"))
            break
        except baixador.ErroDownload as e:
            barra.fim()
            mostrar("")
            mostrar(c(T(f"Não foi possível baixar {_descricao(item)}: {e}",
                        f"Could not download {_descricao(item)}: {e}"), "vermelho"))
            ok = False
            _lembrar(sessao, T(f"o download de {_descricao(item)} não terminou ({e}). Use /baixar para tentar de novo",
                               f"the {_descricao(item)} download did not finish ({e}). Use /baixar to try again"))
            break
    if entradas:
        try:
            sessao.manifesto = baixador.registrar(raiz, sessao.manifesto, entradas)
        except integridade.ErroIntegridade as e:
            mostrar(c(T(f"Os arquivos foram baixados, mas o manifesto não pôde ser atualizado: {e}",
                        f"The files were downloaded, but the manifest could not be updated: {e}"), "vermelho"))
            return False
        if ok and isinstance(getattr(sessao, "avisos_extra", None), list):
            sessao.avisos_extra[:] = [a for a in sessao.avisos_extra if "/baixar" not in a]
        prontos = {e.caminho.casefold() for e in entradas}
        sessao.faltando_extras = tuple(r for r in sessao.faltando_extras if r.casefold() not in prontos)
        mostrar(c(T(f"A impressão digital do Nomad mudou porque entraram o motor e o modelo. Nova impressão: "
                    f"{sessao.manifesto.impressao_digital}",
                    f"Nomad's fingerprint changed because the engine and model were added. New fingerprint: "
                    f"{sessao.manifesto.impressao_digital}"), "cinza"))
    return ok


def _lembrar(sessao, texto: str) -> None:
    """O banner do chat limpa a tela: o aviso volta logo abaixo dele."""
    avisos = getattr(sessao, "avisos_extra", None)
    if isinstance(avisos, list) and texto not in avisos:
        avisos.append(texto)


def _descricao(item: baixador.Item) -> str:
    if item.chave.startswith("motor"):
        return T("motor de IA", "AI engine")
    return T("modelo Normal", "Normal model") if item.chave == "modelo_normal" else T("modelo Lite", "Lite model")
