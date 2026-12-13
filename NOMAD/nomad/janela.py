"""
Janela gráfica de chat do Nomad (Etapa B).

Aberta pelo inicio.py com `--janela` (no app, via pythonw, sem terminal).
A janela é só uma INTERFACE: o núcleo do Nomad roda numa tarefa separada
(ponte.py) e continua sendo o mesmo do terminal. Nenhum botão executa nada
por conta própria: os botões só respondem às perguntas do Nomad ou digitam
um comando /, e tudo passa pelo porteiro como sempre.

O que a janela tem:
- barra de cima com só quatro informações: a edição (na cor dela), se é
  OFICIAL ou NÃO OFICIAL, o idioma e a versão (nome + número). Nunca o nome
  do modelo de IA;
- área de conversa com as cores do terminal e fonte monoespaçada;
- botões conforme a pergunta (Sim/Não, edições, opções); confirmações
  fortes continuam DIGITADAS;
- quando o Nomad espera uma resposta, a área de resposta fica amarela e
  pisca uma vez;
- botão Parar enquanto o Nomad trabalha (o mesmo que Ctrl+C);
- barra de progresso de verdade, com tempo restante e botão Cancelar;
- botões Status, Edição, Idioma, Leigo/Técnico e Atualizar (digitam o
  comando por você).
Se a janela não puder abrir, o inicio.py volta para o terminal.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Callable

from . import NOME, VERSAO, ponte, terminal
from .idioma import T

# Tema escuro
FUNDO = "#0f1115"
PAINEL = "#171a21"
BOTAO = "#262b35"
BOTAO_ATIVO = "#323846"
TEXTO = "#d6dae0"
CORES = {"vermelho": "#ff6b6b", "amarelo": "#f2c94c", "verde": "#6fcf7f", "ciano": "#56c8d8", "azul": "#5B8CFF",
         "cinza": "#8b929c", "magenta": "#d48be0"}
FUNDO_ALERTA = "#3a3212"
DESLIGADO = "#6b717c"             # texto de botão que no momento não faz nada
FONTES_MONO = ("Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Courier New")
INTERVALO_MS = 30                 # de quanto em quanto tempo a janela lê o que o Nomad escreveu
MAX_EVENTOS_POR_VEZ = 400
ESPERA_AO_FECHAR_S = 10           # tempo para o núcleo encerrar (e fechar o motor) ao fechar a janela


def abrir(fluxo: Callable[[Callable[[str], str], Callable[[str], None]], int], comandos: bool = True) -> int | None:
    """Abre a janela e roda o Nomad nela. Devolve o código de saída, ou None se a janela não pôde abrir."""
    try:
        import tkinter as tk
        raiz = tk.Tk()
    except Exception:  # noqa: BLE001 — sem Tkinter ou sem tela: o inicio.py usa o terminal
        return None
    return rodar(raiz, lambda p: Janela(raiz, p, comandos), fluxo)


def rodar(raiz, montar: Callable[[ponte.Ponte], object], fluxo) -> int | None:
    """Liga o núcleo do Nomad a uma janela já criada e roda até ela fechar.

    montar(p) cria a interface (a janela de chat ou o aplicativo 8.0). Se montar falhar,
    nada foi iniciado: devolve None e o inicio.py tenta o próximo jeito de abrir.
    """
    p = ponte.Ponte()
    antigos = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = ponte.Saida(p)
    terminal.forcar_cores()
    terminal.observador_progresso = p.progresso
    os.environ["COLUMNS"] = "120"              # o banner grande cabe na janela
    try:
        try:
            montar(p)
        except Exception:  # noqa: BLE001 — a interface não montou: o núcleo nem começou
            try:
                raiz.destroy()
            except Exception:  # noqa: BLE001
                pass
            return None
        p.iniciar(fluxo)
        raiz.mainloop()
    finally:
        sys.stdout, sys.stderr = antigos
        terminal.observador_progresso = None
    p.fechar()
    p.aguardar_fim(ESPERA_AO_FECHAR_S)
    return p.codigo_saida if p.codigo_saida is not None else 0


class Janela:
    def __init__(self, raiz, p: ponte.Ponte, comandos: bool = True, pai=None, topo: bool = True) -> None:
        """pai: onde montar a conversa (no aplicativo 8.0, a aba Conversa); sem pai, ocupa a janela toda.
        topo=False esconde a barra de cima (o aplicativo já mostra edição, OFICIAL, idioma e versão)."""
        import tkinter as tk
        from tkinter import font as tkfont

        self.tk = tk
        self.raiz = raiz
        self.p = p
        self.pergunta: ponte.Pergunta | None = None
        self.rotulo_pergunta: list = []
        self._viva = False
        self._fechando = False
        self._terminou = False
        self._progresso_inicio: dict[str, float] = {}
        self._historico: list[str] = []
        self._pos_historico = 0
        self._ultimo_estado: dict = {}
        self.observador: Callable[[tuple], None] | None = None

        self.embutida = pai is not None
        base = pai if pai is not None else raiz
        if not self.embutida:
            raiz.title(f"{NOME} {VERSAO}")
            raiz.configure(bg=FUNDO)
            raiz.geometry("1000x720")
            raiz.minsize(720, 480)
            raiz.protocol("WM_DELETE_WINDOW", self.ao_fechar)

        familias = set(tkfont.families(raiz))
        familia = next((f for f in FONTES_MONO if f in familias), "TkFixedFont")
        self.fonte = tkfont.Font(raiz, family=familia, size=11)
        self.fonte_negrito = tkfont.Font(raiz, family=familia, size=11, weight="bold")
        self.fonte_italico = tkfont.Font(raiz, family=familia, size=11, slant="italic")
        self.fonte_ni = tkfont.Font(raiz, family=familia, size=11, weight="bold", slant="italic")
        self.fonte_ui = tkfont.Font(raiz, family=familia, size=10)

        # --- barra de cima: edição · OFICIAL · idioma · versão -------------
        barra_topo = tk.Frame(base, bg=PAINEL, padx=12, pady=6)
        if topo:
            barra_topo.pack(side="top", fill="x")
        self.lbl_edicao = tk.Label(barra_topo, bg=PAINEL, fg=TEXTO, font=self.fonte_negrito)
        self.lbl_oficial = tk.Label(barra_topo, bg=PAINEL, fg=TEXTO, font=self.fonte_negrito)
        self.lbl_idioma = tk.Label(barra_topo, bg=PAINEL, fg=TEXTO, font=self.fonte_ui)
        self.lbl_versao = tk.Label(barra_topo, bg=PAINEL, fg=TEXTO, font=self.fonte_ui)
        for i, w in enumerate((self.lbl_edicao, self.lbl_oficial, self.lbl_idioma, self.lbl_versao)):
            if i:
                tk.Label(barra_topo, text="·", bg=PAINEL, fg=CORES["cinza"], font=self.fonte_ui).pack(side="left", padx=4)
            w.pack(side="left")

        # --- botões de comando (embaixo) ------------------------------------
        # (no Atualizar Nomad, comandos=False: a barra fica escondida; o aviso da IA também não se aplica)
        self.barra_comandos = tk.Frame(base, bg=PAINEL, padx=8, pady=6)
        if comandos:
            self.barra_comandos.pack(side="bottom", fill="x")
        self.btn_comandos: dict[str, object] = {}
        for chave in ("status", "edicao", "idioma", "modo", "atualizar"):
            b = self._botao(self.barra_comandos, "", lambda c=chave: self.comando_rapido(c))
            b.pack(side="left", padx=(0, 6))
            self.btn_comandos[chave] = b
        # "Mais": os outros comandos, para não precisar digitar nenhum
        self.btn_mais = tk.Menubutton(self.barra_comandos, text="", bg=BOTAO, fg=TEXTO, activebackground=BOTAO_ATIVO,
                                      activeforeground=TEXTO, relief="flat", bd=0, padx=12, pady=4, font=self.fonte_ui,
                                      highlightthickness=0, disabledforeground=DESLIGADO, cursor="hand2")
        self.menu_mais = tk.Menu(self.btn_mais, tearoff=0, bg=PAINEL, fg=TEXTO, activebackground=BOTAO_ATIVO,
                                 activeforeground=TEXTO, font=self.fonte_ui, bd=0)
        self.btn_mais.configure(menu=self.menu_mais)
        self.btn_mais.pack(side="left", padx=(0, 6))
        self.btn_comandos["mais"] = self.btn_mais
        self.lbl_ia = tk.Label(self.barra_comandos, bg=PAINEL, fg=CORES["cinza"], font=self.fonte_ui)
        self.lbl_ia.pack(side="right")

        # --- área de resposta (fica amarela quando o Nomad espera você) -----
        self.area = tk.Frame(base, bg=FUNDO, padx=8, pady=6, highlightthickness=2, highlightbackground=FUNDO,
                             highlightcolor=FUNDO)
        self.area.pack(side="bottom", fill="x")
        self.lbl_aviso = tk.Label(self.area, bg=FUNDO, fg=CORES["amarelo"], font=self.fonte_ui, anchor="w")
        self.botoes = tk.Frame(self.area, bg=FUNDO)
        linha = tk.Frame(self.area, bg=FUNDO)
        linha.pack(side="bottom", fill="x", pady=(4, 0))
        self.entrada = tk.Entry(linha, bg=PAINEL, fg=TEXTO, insertbackground=TEXTO, relief="flat",
                                font=self.fonte, disabledbackground=PAINEL, disabledforeground=CORES["cinza"])
        self.entrada.pack(side="left", fill="x", expand=True, ipady=6)
        self.entrada.bind("<Return>", lambda _e: self.enviar())
        self.entrada.bind("<Up>", lambda _e: self._navegar_historico(-1))
        self.entrada.bind("<Down>", lambda _e: self._navegar_historico(1))
        self.btn_enviar = self._botao(linha, T("Enviar", "Send"), self.enviar)
        self.btn_enviar.pack(side="left", padx=(6, 0))
        self.btn_parar = self._botao(linha, T("Parar", "Stop"), self.parar, cor=CORES["vermelho"])
        self.btn_parar.pack(side="left", padx=(6, 0))

        # --- barra de progresso (aparece só durante tarefas com barra) ------
        from tkinter import ttk
        estilo = ttk.Style(raiz)
        try:
            estilo.theme_use("clam")
        except tk.TclError:
            pass
        estilo.configure("Nomad.Horizontal.TProgressbar", troughcolor=PAINEL, background=CORES["ciano"],
                         bordercolor=PAINEL, lightcolor=CORES["ciano"], darkcolor=CORES["ciano"])
        self.quadro_progresso = tk.Frame(base, bg=FUNDO, padx=8, pady=4)
        self.lbl_progresso = tk.Label(self.quadro_progresso, bg=FUNDO, fg=TEXTO, font=self.fonte_ui, anchor="w")
        self.lbl_progresso.pack(side="left")
        self.barra = ttk.Progressbar(self.quadro_progresso, style="Nomad.Horizontal.TProgressbar", maximum=1000,
                                     mode="determinate")
        self.barra.pack(side="left", fill="x", expand=True, padx=8)
        self.lbl_restante = tk.Label(self.quadro_progresso, bg=FUNDO, fg=CORES["cinza"], font=self.fonte_ui)
        self.lbl_restante.pack(side="left")
        self.btn_cancelar = self._botao(self.quadro_progresso, T("Cancelar", "Cancel"), self.parar,
                                        cor=CORES["vermelho"])
        self.btn_cancelar.pack(side="left", padx=(8, 0))

        # --- conversa -------------------------------------------------------
        meio = tk.Frame(base, bg=FUNDO)
        meio.pack(side="top", fill="both", expand=True)
        rolagem = tk.Scrollbar(meio, bg=PAINEL, troughcolor=FUNDO, activebackground=BOTAO_ATIVO, relief="flat")
        rolagem.pack(side="right", fill="y")
        self.texto = tk.Text(meio, bg=FUNDO, fg=TEXTO, font=self.fonte, wrap="word", relief="flat", padx=12,
                             pady=10, insertbackground=TEXTO, selectbackground=BOTAO_ATIVO,
                             yscrollcommand=rolagem.set, state="disabled", cursor="arrow", highlightthickness=0)
        self.texto.pack(side="left", fill="both", expand=True)
        rolagem.configure(command=self.texto.yview)
        for nome, cor in CORES.items():
            self.texto.tag_configure(nome, foreground=cor)
        self.texto.tag_configure("negrito", font=self.fonte_negrito)
        self.texto.tag_configure("italico", font=self.fonte_italico)
        self.texto.tag_configure("negrito_italico", font=self.fonte_ni)
        self.texto.tag_configure("resposta", foreground=TEXTO)

        self.atualizar_estado()
        self._atualizar_controles()
        self.entrada.focus_set()
        raiz.after(INTERVALO_MS, self._processar)
        raiz.after(500, self._ciclo_estado)

    # ---------------------------------------------------------- utilidades --
    def _botao(self, pai, texto: str, comando, cor: str | None = None):
        return self.tk.Button(pai, text=texto, command=comando, bg=BOTAO, fg=cor or TEXTO, activebackground=BOTAO_ATIVO,
                              activeforeground=cor or TEXTO, relief="flat", bd=0, padx=12, pady=4,
                              font=self.fonte_ui, highlightthickness=0, disabledforeground=DESLIGADO,
                              cursor="hand2")

    @staticmethod
    def _tags(etiquetas: tuple[str, ...]) -> tuple[str, ...]:
        estilos = {"negrito", "italico"} & set(etiquetas)
        cores = tuple(e for e in etiquetas if e in CORES)
        if len(estilos) == 2:
            return ("negrito_italico", *cores)
        return (*estilos, *cores)

    def _inserir(self, segs) -> None:
        for texto, etiquetas in segs:
            self.texto.insert("end", texto, self._tags(etiquetas))

    def _apagar_viva(self) -> None:
        if self._viva:
            self.texto.delete("viva", "end-1c")
            self._viva = False

    def _escrever(self, funcao) -> None:
        no_fim = self.texto.yview()[1] >= 0.999
        self.texto.configure(state="normal")
        try:
            funcao()
        finally:
            self.texto.configure(state="disabled")
        if no_fim:
            self.texto.see("end")

    def _linha(self, segs) -> None:
        def f():
            self._apagar_viva()
            self._inserir(segs)
            self.texto.insert("end", "\n")
        self._escrever(f)

    def _definir_viva(self, segs) -> None:
        def f():
            self._apagar_viva()
            if segs:
                self.texto.mark_set("viva", "end-1c")
                self.texto.mark_gravity("viva", "left")
                self._inserir(segs)
                self._viva = True
        self._escrever(f)

    # ------------------------------------------------- eventos do núcleo --
    def _processar(self) -> None:
        try:
            for _ in range(MAX_EVENTOS_POR_VEZ):
                try:
                    ev = self.p.eventos.get_nowait()
                except Exception:  # noqa: BLE001 — fila vazia
                    break
                self.tratar(ev)
        finally:
            self._atualizar_controles()
            if not self._destruida():
                self.raiz.after(INTERVALO_MS, self._processar)

    def _destruida(self) -> bool:
        try:
            return not self.raiz.winfo_exists()
        except self.tk.TclError:
            return True

    def tratar(self, ev: tuple) -> None:
        self._tratar(ev)
        if self.observador is not None:            # o aplicativo (8.0) acompanha o que o Nomad escreve e pergunta
            try:
                self.observador(ev)
            except self.tk.TclError:
                pass

    def _tratar(self, ev: tuple) -> None:
        tipo = ev[0]
        if tipo == "linha":
            self._linha(ev[1])
        elif tipo == "viva":
            self._definir_viva(ev[1])
        elif tipo == "limpar":
            def f():
                self.texto.delete("1.0", "end")
                self._viva = False
            self._escrever(f)
        elif tipo == "pergunta":
            self.mostrar_pergunta(ev[1], ev[2])
        elif tipo == "respondida":
            self.limpar_pergunta()
        elif tipo == "progresso":
            self.mostrar_progresso(ev[1], ev[2])
        elif tipo == "terminou":
            self.ao_terminar(ev[1])

    def mostrar_pergunta(self, segs, pergunta: ponte.Pergunta) -> None:
        self.pergunta, self.rotulo_pergunta = pergunta, segs
        self._definir_viva(segs)                 # o rótulo aparece na conversa, como no terminal
        for w in self.botoes.winfo_children():
            w.destroy()
        if pergunta.botoes:
            self.botoes.pack(side="bottom", fill="x")
        if pergunta.seletor:
            self.botoes.pack(side="bottom", fill="x")
            rotulo = T("Escolher pasta...", "Choose folder...") if pergunta.seletor == "pasta" \
                else T("Escolher arquivo...", "Choose file...")
            self._botao(self.botoes, rotulo, lambda t=pergunta.seletor: self.escolher_caminho(t),
                        cor=CORES["ciano"]).pack(side="left", padx=(0, 6), pady=(2, 2))
        for b in pergunta.botoes:
            self._botao(self.botoes, b.rotulo, lambda r=b.resposta, t=b.rotulo: self.enviar(r, eco=t),
                        cor=CORES.get(b.cor or "")).pack(side="left", padx=(0, 6), pady=(2, 2))
        if pergunta.tipo == "digitado":
            self._aviso(T("O Nomad espera você: digite exatamente o que foi pedido e aperte Enter.",
                                            "Nomad is waiting for you: type exactly what was asked and press Enter."))
        elif pergunta.espera_voce:
            self._aviso(T("O Nomad espera sua resposta.", "Nomad is waiting for your answer."))
        else:
            self._aviso("")
        if pergunta.espera_voce:
            self.alerta(True)
            self.raiz.after(180, lambda: self.alerta(False))   # pisca uma vez
            self.raiz.after(360, lambda: self.alerta(self.pergunta is pergunta))
        self.entrada.configure(state="normal")
        self.entrada.focus_set()

    def limpar_pergunta(self) -> None:
        self.pergunta = None
        for w in self.botoes.winfo_children():
            w.destroy()
        self.botoes.pack_forget()
        self._aviso("")
        self.alerta(False)

    def _aviso(self, texto: str) -> None:
        """Linha amarela acima dos botões; some quando não há aviso."""
        self.lbl_aviso.configure(text=texto)
        if texto:
            self.lbl_aviso.pack(side="top", fill="x")
        else:
            self.lbl_aviso.pack_forget()

    def alerta(self, ligado: bool) -> None:
        fundo = FUNDO_ALERTA if ligado else FUNDO
        borda = CORES["amarelo"] if ligado else FUNDO
        try:
            self.area.configure(bg=fundo, highlightbackground=borda, highlightcolor=borda)
            for w in (self.lbl_aviso, self.botoes, *self.area.winfo_children()):
                if isinstance(w, (self.tk.Frame, self.tk.Label)):
                    w.configure(bg=fundo)
        except self.tk.TclError:
            pass

    def mostrar_progresso(self, rotulo: str, fracao: float | None) -> None:
        if fracao is None:
            self._progresso_inicio.pop(rotulo, None)
            self.quadro_progresso.pack_forget()
            return
        inicio = self._progresso_inicio.setdefault(rotulo, time.monotonic())
        if self.quadro_progresso.winfo_manager() != "pack":
            self.quadro_progresso.pack(side="bottom", fill="x", before=self.area)
        self.lbl_progresso.configure(text=rotulo)
        self.barra["value"] = int(fracao * 1000)
        decorrido = time.monotonic() - inicio
        if 0.02 < fracao < 1 and decorrido > 1:
            restante = decorrido * (1 - fracao) / fracao
            texto = f"{fracao * 100:.0f}% · " + T("faltam ~", "about ") + _duracao(restante) + T("", " left")
        else:
            texto = f"{fracao * 100:.0f}%"
        self.lbl_restante.configure(text=texto)

    def ao_terminar(self, codigo: int) -> None:
        self._terminou = True
        self.limpar_pergunta()
        self.quadro_progresso.pack_forget()
        if self.p.fechar_ao_terminar or self._fechando:
            self.raiz.destroy()
            return
        self._linha([("", ())])
        self._linha([(T("O Nomad foi encerrado. Você pode fechar esta janela.",
                        "Nomad has stopped. You can close this window."), ("cinza",))])
        self.entrada.configure(state="disabled")

    # ------------------------------------------------------ ações do usuário --
    def enviar(self, resposta: str | None = None, eco: str | None = None) -> None:
        if self.pergunta is None or not self.p.esperando:
            return
        if resposta is None:
            resposta = self.entrada.get()
            eco = resposta
            self.entrada.delete(0, "end")
            if resposta.strip() and self.pergunta.tipo == "chat":
                self._historico.append(resposta)
                self._pos_historico = len(self._historico)
        segs = list(self.rotulo_pergunta) + [(eco if eco is not None else resposta, ())]
        if self.p.responder(resposta):
            self._linha(segs)
            self.limpar_pergunta()

    def comando_rapido(self, chave: str) -> None:
        if self.pergunta is None or self.pergunta.tipo != "chat":
            return
        e = self.p.estado()
        comando = {"status": "/status", "edicao": "/versao", "atualizar": "/atualizar",
                   "idioma": "/idioma " + ("pt" if e.get("idioma") == "en" else "en"),
                   "modo": "/modo " + ("leigo" if e.get("modo") == "tecnico" else "tecnico")}.get(chave, chave)
        self.enviar(comando)

    def _montar_menu_mais(self) -> None:
        self.menu_mais.delete(0, "end")
        for pt, en, comando in (("Baixar a IA", "Download the AI", "/baixar"),
                                ("Desfazer a última ação", "Undo the last action", "/desfazer"),
                                ("Histórico de ações", "Action history", "/historico"),
                                ("Quarentena", "Quarantine", "/quarentena"),
                                ("Nova conversa", "New conversation", "/nova"),
                                ("Modelos de IA", "AI models", "/modelo"),
                                ("Modo simulação (liga/desliga)", "Simulation mode (on/off)", "/simular"),
                                ("Sons (liga/desliga)", "Sounds (on/off)", "/som"),
                                ("Registros deste PC", "This PC's logs", "/logs"),
                                ("Ajuda", "Help", "/ajuda"),
                                ("Limpar a tela", "Clear the screen", "/limpar"),
                                ("Sair", "Exit", "/sair")):
            self.menu_mais.add_command(label=T(pt, en), command=lambda c=comando: self.comando_rapido(c))

    def escolher_caminho(self, tipo: str) -> None:
        """Seletor do Windows para arquivo (.nomad/.zip) ou pasta: a resposta é o caminho escolhido."""
        from tkinter import filedialog
        if tipo == "pasta":
            caminho = filedialog.askdirectory(parent=self.raiz, title=T("Escolha a pasta", "Choose the folder"))
        else:
            caminho = filedialog.askopenfilename(parent=self.raiz, title=T("Escolha o arquivo", "Choose the file"),
                                                 filetypes=[(T("Pacote do Nomad", "Nomad package"), "*.nomad *.zip"),
                                                            (T("Todos os arquivos", "All files"), "*.*")])
        if caminho:
            self.enviar(str(Path(caminho)), eco=str(Path(caminho)))

    def parar(self) -> None:
        if self.p.parar():
            self._situacao_controles = None

    def _navegar_historico(self, passo: int) -> str:
        if not self._historico or self.pergunta is None or self.pergunta.tipo != "chat":
            return "break"
        self._pos_historico = max(0, min(len(self._historico), self._pos_historico + passo))
        self.entrada.delete(0, "end")
        if self._pos_historico < len(self._historico):
            self.entrada.insert(0, self._historico[self._pos_historico])
        return "break"

    def ao_fechar(self) -> None:
        if self._fechando:
            return
        if self.p.ocupado:
            from tkinter import messagebox
            if not messagebox.askyesno(T("Fechar o Nomad?", "Close Nomad?"),
                                       T("O Nomad está trabalhando numa tarefa. Fechar mesmo assim? "
                                         "A tarefa será interrompida.",
                                         "Nomad is working on a task. Close anyway? The task will be interrupted."),
                                       icon="warning", parent=self.raiz):
                return
        self._fechando = True
        if self._terminou or not self.p.rodando:
            self.raiz.destroy()
            return
        self._aviso(T("Fechando o Nomad...", "Closing Nomad..."))
        self.p.fechar()
        limite = time.monotonic() + ESPERA_AO_FECHAR_S

        def esperar() -> None:
            if not self.p.rodando or time.monotonic() > limite:
                self.raiz.destroy()
            else:
                self.raiz.after(100, esperar)
        esperar()

    # -------------------------------------------------- barra e controles --
    def _ciclo_estado(self) -> None:
        if self._destruida():
            return
        self.atualizar_estado()
        self.raiz.after(500, self._ciclo_estado)

    def atualizar_estado(self) -> None:
        e = self.p.estado()
        if e == self._ultimo_estado:
            return
        self._ultimo_estado = e
        nome, versao, oficial = e["nome"], e["versao"], e["oficial"]
        self.lbl_edicao.configure(text=e["edicao"] or "Nomad", fg=CORES.get(e["cor"] or "", TEXTO))
        if oficial is None:
            self.lbl_oficial.configure(text=T("verificando...", "checking..."), fg=CORES["cinza"])
            titulo = f"{nome} {versao}"
        else:
            rotulo = T("OFICIAL", "OFFICIAL") if oficial else T("NÃO OFICIAL", "UNOFFICIAL")
            self.lbl_oficial.configure(text=rotulo, fg=CORES["verde" if oficial else "vermelho"])
            titulo = f"{nome} {versao} · {rotulo}"
        self.lbl_idioma.configure(text="PT" if e["idioma"] == "pt" else "EN")
        self.lbl_versao.configure(text=f"{nome} {versao}")
        if not self.embutida:
            self.raiz.title(titulo)
        ia = e.get("ia")
        aviso_ia = {"carregando": (T("IA carregando...", "AI loading..."), "cinza"),
                    "falhou": (T("IA falhou: use /status", "AI failed: use /status"), "vermelho")}.get(ia or "")
        self.lbl_ia.configure(text=aviso_ia[0] if aviso_ia else "", fg=CORES[aviso_ia[1]] if aviso_ia else TEXTO)
        b = self.btn_comandos
        b["status"].configure(text="Status")
        b["edicao"].configure(text=T("Edição", "Edition"))
        b["idioma"].configure(text="English" if e["idioma"] == "pt" else "Português")
        b["modo"].configure(text=T("Modo técnico", "Technical mode") if e["modo"] != "tecnico"
                            else T("Modo leigo", "Simple mode"))
        b["atualizar"].configure(text=T("Atualizar", "Update"))
        b["mais"].configure(text=T("Mais ▾", "More ▾"))
        self._montar_menu_mais()
        self.btn_enviar.configure(text=T("Enviar", "Send"))
        self.btn_parar.configure(text=T("Parar", "Stop"))
        self.btn_cancelar.configure(text=T("Cancelar", "Cancel"))

    def _atualizar_controles(self) -> None:
        if self._destruida():
            return
        no_chat = self.pergunta is not None and self.pergunta.tipo == "chat"
        ocupado = self.p.ocupado
        situacao = (no_chat, ocupado, self.pergunta is not None)
        if situacao == getattr(self, "_situacao_controles", None):
            return
        self._situacao_controles = situacao
        for b in self.btn_comandos.values():
            b.configure(state="normal" if no_chat else "disabled")
        # Parar e Cancelar nunca ficam "disabled": no Windows o texto de um botão desligado
        # pode sumir. Eles só mudam de cor; fora de uma tarefa, o clique não faz nada.
        for btn in (self.btn_parar, self.btn_cancelar):
            btn.configure(fg=CORES["vermelho"] if ocupado else DESLIGADO,
                          activeforeground=CORES["vermelho"] if ocupado else DESLIGADO,
                          cursor="hand2" if ocupado else "arrow")
        self.btn_enviar.configure(state="normal" if self.pergunta is not None else "disabled")


def _duracao(segundos: float) -> str:
    s = int(round(segundos))
    if s < 60:
        return f"{s} s"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m} min {s:02d} s"
    h, m = divmod(m, 60)
    return f"{h} h {m:02d} min"
