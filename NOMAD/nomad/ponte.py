"""
Ponte entre o núcleo do Nomad e a janela gráfica (Etapa B).

O núcleo (porteiro, cérebro, comandos) continua exatamente o mesmo: ele só
conhece duas funções, `perguntar(rótulo)` e `mostrar(texto)`. Na janela, o
núcleo roda numa tarefa separada e:

- tudo o que ele escreve (print, cores ANSI, "\\r" do indicador "pensando...")
  passa pelo `Interpretador`, que transforma em linhas com cores para a janela;
- cada pergunta é CLASSIFICADA para a janela saber quais botões mostrar
  (Sim/Não, edições, opções [1] [2]...). Confirmações fortes (CONCORDO,
  ATUALIZAR, APAGAR LOGS, NAO OFICIAL, número de itens) nunca viram botão:
  continuam DIGITADAS;
- o botão Parar faz o mesmo que o Ctrl+C do terminal.

Este arquivo não importa o Tkinter: dá para testar tudo sem janela.
A janela é só uma interface: ela não executa nada por conta própria; toda
ação continua passando pelo porteiro, como no terminal.
"""
from __future__ import annotations

import ctypes
import queue
import re
import threading
from dataclasses import dataclass, field, replace
from typing import Callable

from . import NOME, VERSAO, edicoes, idioma

# ---------------------------------------------------------------------------
# Texto com cores ANSI → segmentos com etiquetas (tags) da janela
# ---------------------------------------------------------------------------
_CODIGO_PARA_COR = {"91": "vermelho", "93": "amarelo", "92": "verde", "96": "ciano", "94": "azul", "90": "cinza", "95": "magenta"}
_ESTILOS = {"1": "negrito", "3": "italico"}
_SEQUENCIA = re.compile(r"(\x1b\[[0-9;?]*[A-Za-z]|\r\n|\r|\n)")
_SO_SEQUENCIAS = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

Segmento = tuple[str, tuple[str, ...]]          # (texto, etiquetas: cor e estilos)


def sem_ansi(texto: str) -> str:
    return _SO_SEQUENCIAS.sub("", texto)


class Interpretador:
    """Um mini terminal: entende cores, "\\r" (volta ao começo da linha), apagar linha e limpar tela.

    Devolve eventos:
      ("linha", segmentos)  uma linha terminada (com Enter)
      ("viva", segmentos)   a linha que ainda está sendo escrita (ex.: "pensando... 3 s"); [] = apagar
      ("limpar",)           limpar a tela
    """

    def __init__(self) -> None:
        self.cor: str | None = None
        self.estilos: set[str] = set()
        self.linha: list[Segmento] = []

    def _etiquetas(self) -> tuple[str, ...]:
        return tuple(sorted(self.estilos)) + ((self.cor,) if self.cor else ())

    def _sgr(self, parametros: str) -> None:
        for p in (parametros.split(";") if parametros else ["0"]):
            if p in ("", "0"):
                self.cor, self.estilos = None, set()
            elif p == "39":
                self.cor = None
            elif p == "22":
                self.estilos.discard("negrito")
            elif p == "23":
                self.estilos.discard("italico")
            elif p in _CODIGO_PARA_COR:
                self.cor = _CODIGO_PARA_COR[p]
            elif p in _ESTILOS:
                self.estilos.add(_ESTILOS[p])
            # códigos desconhecidos são ignorados

    def _texto(self, texto: str) -> None:
        tags = self._etiquetas()
        if self.linha and self.linha[-1][1] == tags:
            self.linha[-1] = (self.linha[-1][0] + texto, tags)
        else:
            self.linha.append((texto, tags))

    def alimentar(self, texto: str) -> list[tuple]:
        eventos: list[tuple] = []
        mudou = False
        for parte in _SEQUENCIA.split(texto):
            if not parte:
                continue
            if parte.startswith("\x1b["):
                final, parametros = parte[-1], parte[2:-1]
                if final == "m":
                    self._sgr(parametros)
                elif final == "J" and parametros in ("2", "3"):
                    if parametros == "2":
                        eventos.append(("limpar",))
                    self.linha, mudou = [], False
                elif final == "K":
                    self.linha, mudou = [], True
                # cursor e outras sequências: ignoradas
            elif parte in ("\n", "\r\n"):
                eventos.append(("linha", self.linha))
                self.linha, mudou = [], False
            elif parte == "\r":
                self.linha, mudou = [], True
            else:
                self._texto(parte)
                mudou = True
        if mudou:
            eventos.append(("viva", list(self.linha)))
        return eventos


def segmentos(texto: str) -> list[Segmento]:
    """Converte um texto curto (ex.: um rótulo de pergunta) em segmentos, sem mexer em nenhum estado."""
    i = Interpretador()
    eventos = i.alimentar(texto)
    saida: list[Segmento] = []
    for ev in eventos:
        if ev[0] in ("linha",):
            saida.extend(ev[1])
            saida.append(("\n", ()))
    saida.extend(i.linha)
    return saida


# ---------------------------------------------------------------------------
# Classificação das perguntas → botões
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Botao:
    rotulo: str
    resposta: str
    cor: str | None = None


@dataclass(frozen=True)
class Pergunta:
    tipo: str                       # chat | digitado | sim_nao | opcoes | texto
    botoes: tuple[Botao, ...] = field(default_factory=tuple)
    seletor: str | None = None      # "arquivo" ou "pasta": a janela oferece o seletor do Windows
    titulo: str | None = None       # resumo curto para a janelinha do aplicativo (descrever())
    resumo: tuple[str, ...] = ()

    @property
    def espera_voce(self) -> bool:
        """Toda pergunta que não é o prompt do chat: a janela fica amarela e pisca."""
        return self.tipo != "chat"


_MAIUSCULAS = "A-ZÁÀÂÃÉÊÍÓÔÕÚÇ"
# "digite CONCORDO", "type UPDATE", "digite APAGAR LOGS", "digite NAO OFICIAL", "digite ASSINAR"
_FORTE = re.compile(rf"\b(?:digite|digitar|type)\s+([{_MAIUSCULAS}]{{3,}}(?:\s[{_MAIUSCULAS}]{{3,}})?)\b")
_ITENS = re.compile(r"n[úu]mero de itens|number of items", re.IGNORECASE)
_SIM_NAO = re.compile(r"\[(?:S/N|Y/N)\]", re.IGNORECASE)
_SIM_DIGITADO = re.compile(r'(?:digite|type)\s+"(?:sim|yes)"', re.IGNORECASE)
_MENU_EDICAO = re.compile(r"^(?:Escolha|Choose) \(Enter = ")
_OPCAO = re.compile(r"\[([0-9A-Za-z])\]\s+([^\[\(\n]+?)(?=\s{2,}|\s*\[|\s*\(|\s*$)")
_ENTER_CANCELA = re.compile(r"\(Enter (?:cancela|cancels)\)", re.IGNORECASE)


def classificar(rotulo: str, tipo: str | None = None) -> Pergunta:
    """Decide quais botões a janela mostra para uma pergunta do núcleo (o rótulo já sem cores)."""
    if tipo == "chat":
        return Pergunta("chat")
    texto = rotulo.strip()
    if _FORTE.search(texto) or _ITENS.search(texto):
        return Pergunta("digitado")                  # confirmação forte: sempre digitada, nunca botão
    ingles = idioma.ingles()
    if _SIM_NAO.search(texto):
        return Pergunta("sim_nao", (Botao("Yes" if ingles else "Sim", "s", "verde"),
                                    Botao("No" if ingles else "Não", "n", "vermelho")))
    if _SIM_DIGITADO.search(texto):
        return Pergunta("sim_nao", (Botao("Yes" if ingles else "Sim", "sim", "verde"),
                                    Botao("No" if ingles else "Não", "não", "vermelho")))
    if _MENU_EDICAO.search(texto):
        botoes = [Botao(edicoes.POR_CODIGO[c].nome, n, edicoes.POR_CODIGO[c].cor)
                  for n, c in (("1", "p"), ("2", "l"), ("0", "0"))]
        return Pergunta("opcoes", tuple(botoes))       # só as edições: o idioma fica no botão de baixo
    opcoes = [Botao(m.group(2).strip().rstrip(":"), m.group(1).lower()) for m in _OPCAO.finditer(texto)]
    if len(opcoes) >= 2:
        if _ENTER_CANCELA.search(texto):
            opcoes.append(Botao("Cancel" if ingles else "Cancelar", ""))
        return Pergunta("opcoes", tuple(opcoes))
    return Pergunta("texto")


# ---------------------------------------------------------------------------
# A ponte
# ---------------------------------------------------------------------------
_FECHAR = object()
_atual: "Ponte | None" = None


def atual() -> "Ponte | None":
    """A ponte da janela aberta (None no terminal)."""
    return _atual


def sugerir(botoes: list[tuple[str, str]] | None = None, seletor: str | None = None) -> None:
    """Botões (rótulo, resposta) ou seletor de arquivo/pasta para a PRÓXIMA pergunta, só na janela.
    No terminal não faz nada: a pergunta continua aceitando a resposta digitada."""
    p = _atual
    if p is not None and p._thread is threading.current_thread():
        p._sugestao = (tuple(Botao(r, v) for r, v in (botoes or ())), seletor)


def descrever(titulo: str, linhas: list[str] | tuple[str, ...] = ()) -> None:
    """Título e poucas linhas que a janelinha do aplicativo mostra na PRÓXIMA pergunta, no lugar do
    texto da conversa. No terminal não faz nada (lá aparece o texto completo, como sempre)."""
    p = _atual
    if p is not None and p._thread is threading.current_thread():
        p._descricao = (str(titulo), tuple(str(l) for l in linhas if l))


class Saida:
    """Substitui o sys.stdout na janela (com pythonw não existe console)."""
    encoding = "utf-8"
    errors = "replace"

    def __init__(self, ponte: "Ponte") -> None:
        self._ponte = ponte

    def write(self, texto: str) -> int:
        self._ponte.escrever(str(texto))
        return len(texto)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return True                  # assim o indicador "pensando... 3 s" e as barras funcionam

    def fileno(self) -> int:
        raise OSError("a janela do Nomad não tem descritor de arquivo")

    def reconfigure(self, **_kw) -> None:
        pass


class Ponte:
    def __init__(self) -> None:
        self.eventos: queue.Queue = queue.Queue()
        self._respostas: queue.Queue = queue.Queue()
        self._interp = Interpretador()
        self._trava = threading.Lock()
        self._thread: threading.Thread | None = None
        self._esperando = False
        self._fechada = False
        self.fonte_estado: Callable[[], dict] | None = None     # o chat informa edição, idioma, IA...
        self.fechar_ao_terminar = False                         # True depois do /sair
        self.codigo_saida: int | None = None
        self._sugestao: tuple | None = None                     # (botões, seletor) para a próxima pergunta
        self._descricao: tuple | None = None                    # (título, linhas) para a próxima pergunta

    # ------------------------------------------------------------ saída --
    def escrever(self, texto: str) -> None:
        with self._trava:
            eventos = self._interp.alimentar(texto)
        for ev in eventos:
            self.eventos.put(ev)

    def progresso(self, rotulo: str, fracao: float | None) -> None:
        """Chamado pela terminal.BarraProgresso: None = a barra terminou."""
        self.eventos.put(("progresso", rotulo, fracao))

    # --------------------------------------------------------- perguntas --
    def perguntar(self, rotulo: str, tipo: str | None = None) -> str:
        """Bloqueia o núcleo até a janela responder. Janela fechada → EOFError (como no terminal)."""
        if self._fechada:
            raise EOFError
        while not self._respostas.empty():           # descarta respostas velhas
            try:
                self._respostas.get_nowait()
            except queue.Empty:
                break
        pergunta = classificar(sem_ansi(rotulo), tipo)
        sugestao, self._sugestao = self._sugestao, None
        if sugestao and pergunta.tipo not in ("chat", "digitado"):
            botoes, seletor = sugestao
            pergunta = Pergunta("opcoes" if botoes else pergunta.tipo, botoes or pergunta.botoes, seletor)
        descricao, self._descricao = self._descricao, None
        if descricao and pergunta.tipo != "chat":
            pergunta = replace(pergunta, titulo=descricao[0], resumo=descricao[1])
        with self._trava:
            self._esperando = True
        self.eventos.put(("pergunta", segmentos(rotulo), pergunta))
        try:
            while True:
                try:
                    resposta = self._respostas.get(timeout=0.1)
                except queue.Empty:
                    if self._fechada:
                        raise EOFError from None
                    continue
                if resposta is _FECHAR:
                    raise EOFError
                return resposta
        finally:
            with self._trava:
                self._esperando = False
            self.eventos.put(("respondida",))

    def perguntar_chat(self, rotulo: str) -> str:
        return self.perguntar(rotulo, "chat")

    def responder(self, texto: str) -> bool:
        with self._trava:
            if not self._esperando:
                return False
        self._respostas.put(texto)
        return True

    # ------------------------------------------------------ estado/tarefa --
    @property
    def esperando(self) -> bool:
        return self._esperando

    @property
    def rodando(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def ocupado(self) -> bool:
        """O núcleo está trabalhando (não está esperando o usuário)."""
        with self._trava:
            return self.rodando and not self._esperando

    def estado(self) -> dict:
        """O que a barra de cima mostra: edição, OFICIAL ou não, idioma e versão (sem o nome do modelo)."""
        base = {"nome": NOME, "versao": VERSAO, "edicao": None, "cor": None, "oficial": None,
                "idioma": "en" if idioma.ingles() else "pt", "modo": "leigo", "ia": None}
        if self.fonte_estado is not None:
            try:
                base.update(self.fonte_estado())
            except Exception:  # noqa: BLE001 — a barra de cima nunca derruba a janela
                pass
        return base

    def iniciar(self, fluxo: Callable[[Callable[[str], str], Callable[[str], None]], int]) -> None:
        """Roda o Nomad (o mesmo fluxo do terminal) numa tarefa separada."""
        global _atual
        _atual = self

        def rodar() -> None:
            codigo = 1
            try:
                codigo = fluxo(self.perguntar, print)
            except (KeyboardInterrupt, EOFError):
                codigo = 130
            except Exception as e:  # noqa: BLE001
                self.escrever(f"\x1b[91mErro inesperado no Nomad ({type(e).__name__}).\x1b[0m\n")
                codigo = 1
            finally:
                global _atual
                self.codigo_saida = codigo
                if _atual is self:
                    _atual = None
                self.eventos.put(("terminou", codigo))

        self._thread = threading.Thread(target=rodar, name="nomad-nucleo", daemon=True)
        self._thread.start()

    def parar(self) -> bool:
        """Botão Parar / Cancelar: o mesmo que apertar Ctrl+C no terminal."""
        with self._trava:
            if not (self.rodando and not self._esperando):
                return False
            ident = self._thread.ident
        if ident is None:
            return False
        afetadas = ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(ident),
                                                              ctypes.py_object(KeyboardInterrupt))
        return afetadas == 1

    def fechar(self) -> None:
        """A janela vai fechar: a pergunta pendente vira "fim da entrada" e o núcleo encerra (o motor fecha junto)."""
        self._fechada = True
        self._respostas.put(_FECHAR)
        self.parar()

    def aguardar_fim(self, segundos: float) -> bool:
        if self._thread is not None:
            self._thread.join(segundos)
        return not self.rodando
