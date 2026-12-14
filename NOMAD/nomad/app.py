"""
O aplicativo do Nomad (versão 8.0): janela com barra lateral, nas cores da logo.

Feito com CustomTkinter (vai junto em nomad/_libs). Como a janela de chat
(janela.py), o aplicativo é só uma INTERFACE: o núcleo do Nomad roda numa
tarefa separada (ponte.py) e todo pedido de ação passa pelo porteiro como
sempre.

Abas:
- Início: dados do PC (dados_pc.py, só leitura).
- Conversa: a conversa com o Nomad (a mesma janela de chat, aqui dentro).
- Verificar: procurar mineradoras, sinais de ransomware e processos pesados.
- Quarentena: os arquivos isolados, com Restaurar e Apagar (vai para a Lixeira).
- Histórico: as ações feitas, com Desfazer (uma ação ou o pedido inteiro).
- Ajustes: edição, idioma, jeito de explicar, sons, fundo translúcido e manutenção.

Como as abas agem sem a Conversa: cada botão manda um comando / ao núcleo
(o mesmo que alguém digitaria), e o resultado aparece na própria aba. Se o
núcleo pedir confirmação, aparece uma janelinha por cima da aba, com os
mesmos botões da Conversa; confirmações fortes continuam DIGITADAS. Tudo fica
registrado como sempre, e a Conversa mostra uma linha com o que a aba pediu.
As abas Quarentena e Histórico só LEEM os arquivos para montar a lista.

Se o CustomTkinter faltar ou der erro, o inicio.py abre a janela de chat antiga.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
from collections import deque
from datetime import datetime
from pathlib import Path, PureWindowsPath
from typing import Callable

from . import NOME, VERSAO, aparencia, dados_pc, janela as _janela, ponte, tema
from .idioma import T, ingles

RECURSOS = Path(__file__).resolve().parent / "recursos"
RAIZ_NOMAD = Path(__file__).resolve().parent.parent
INTERVALO_DADOS_S = 2.0           # dados do PC: de 2 em 2 segundos
INTERVALO_TELA_MS = 400           # a tela confere o estado do Nomad
ABAS = ("inicio", "conversa", "verificar", "quarentena", "historico", "ajustes")
LINHAS_DE_CONTEXTO = 40           # o que aparece na janelinha de confirmação, acima da pergunta
_ID_SEGURO = re.compile(r"^[\w\-]{1,64}$")
_reiniciar_depois_de_fechar = False   # "Reiniciar agora" (Ajustes): abre o Nomad de novo quando este fechar


def abrir(fluxo: Callable, ctk=None) -> int | None:
    """Abre o aplicativo e roda o Nomad nele. None = não deu para abrir (o inicio.py tenta a janela antiga)."""
    aparencia.definir_identidade(aparencia.ID_APLICATIVO)   # ícone do Nomad na barra de tarefas
    try:
        if ctk is None:
            import customtkinter as ctk
        ctk.set_appearance_mode("dark")
        raiz = ctk.CTk()
    except Exception:  # noqa: BLE001 — sem CustomTkinter ou sem tela
        return None
    codigo = _janela.rodar(raiz, lambda p: App(raiz, p, ctk), fluxo)
    if _reiniciar_depois_de_fechar:
        reabrir()
    return codigo


def reabrir(executar=subprocess.Popen) -> bool:
    """Abre o Nomad de novo (o mesmo inicio.py, que confere a integridade antes), sem janela de terminal.

    Só é chamado depois que este Nomad fechou de vez (e o motor da IA junto), para as duas
    cópias não disputarem o motor.
    """
    python = Path(sys.executable)
    sem_console = python.with_name("pythonw.exe")
    if os.name == "nt" and sem_console.is_file():
        python = sem_console
    comando = [str(python), "-I", "-B", "-X", "utf8", str(RAIZ_NOMAD / "nomad" / "inicio.py"), "--janela"]
    opcoes = {"cwd": str(RAIZ_NOMAD), "close_fds": True}
    if os.name == "nt":
        opcoes["creationflags"] = 0x00000008 | 0x00000200      # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        executar(comando, **opcoes)
        return True
    except OSError:
        return False


def _fonte(ctk, tamanho: int, negrito: bool = False, mono: bool = False):
    familias = ("Cascadia Mono", "Consolas") if mono else ("Segoe UI",)
    try:
        import tkinter.font as tkfont
        existentes = set(tkfont.families())
        familia = next((f for f in familias if f in existentes), None)
    except Exception:  # noqa: BLE001
        familia = None
    peso = "bold" if negrito else "normal"
    return ctk.CTkFont(family=familia, size=tamanho, weight=peso) if familia else ctk.CTkFont(size=tamanho, weight=peso)


class Acao:
    """Um comando pedido por uma aba, até o núcleo voltar a esperar a conversa."""

    def __init__(self, pagina: "Pagina", comando: str) -> None:
        self.pagina, self.comando = pagina, comando


class App:
    def __init__(self, raiz, p: ponte.Ponte, ctk) -> None:
        import tkinter as tk
        self.tk, self.ctk, self.raiz, self.p = tk, ctk, raiz, p
        self.aba_atual: str | None = None
        self._pronto = False                      # o Nomad já chegou à conversa normal (pergunta "chat")
        self._dados: dados_pc.DadosPC | None = None
        self._parar_coleta = threading.Event()
        self.acao: Acao | None = None
        self._recentes: deque = deque(maxlen=LINHAS_DE_CONTEXTO)   # linhas desde a última pergunta
        self._reconstruir_depois = False

        raiz.title(f"{NOME} {VERSAO}")
        raiz.geometry("1200x780")
        raiz.minsize(980, 640)
        self.translucido = self._preparar_fundo()
        raiz.configure(fg_color=tema.FUNDO)
        self._icone()

        self.f = {"titulo": _fonte(ctk, 26, True), "grande": _fonte(ctk, 24, True), "normal": _fonte(ctk, 14),
                  "medio": _fonte(ctk, 15, True), "pequeno": _fonte(ctk, 12), "marca": _fonte(ctk, 20, True),
                  "nav": _fonte(ctk, 15), "mono": _fonte(ctk, 12, mono=True)}

        # --- barra lateral ---------------------------------------------------
        lateral = ctk.CTkFrame(raiz, width=224, corner_radius=0, fg_color=tema.LATERAL, border_width=0)
        lateral.pack(side="left", fill="y")
        lateral.pack_propagate(False)
        marca = ctk.CTkFrame(lateral, fg_color="transparent")
        marca.pack(fill="x", padx=18, pady=(24, 20))
        if self._logo is not None:
            tk.Label(marca, image=self._logo, bg=tema.LATERAL, bd=0).pack(side="left")
        ctk.CTkLabel(marca, text="NOMAD", font=self.f["marca"], text_color=tema.TEXTO).pack(side="left", padx=10)

        self.nav: dict[str, object] = {}
        for chave in ABAS:
            b = ctk.CTkButton(lateral, text="", anchor="w", height=42, corner_radius=10, font=self.f["nav"],
                              fg_color="transparent", hover_color=tema.BOTAO, text_color=tema.TEXTO_FRACO,
                              command=lambda c=chave: self.mostrar(c))
            b.pack(fill="x", padx=14, pady=2)
            self.nav[chave] = b

        cartao = ctk.CTkFrame(lateral, fg_color=tema.CARTAO, corner_radius=10)
        cartao.pack(side="bottom", fill="x", padx=14, pady=16)
        self.lbl_versao = ctk.CTkLabel(cartao, text="", font=self.f["medio"], text_color=tema.TEXTO, anchor="w")
        self.lbl_versao.pack(fill="x", padx=12, pady=(10, 0))
        self.lbl_oficial = ctk.CTkLabel(cartao, text="", font=self.f["pequeno"], anchor="w")
        self.lbl_oficial.pack(fill="x", padx=12)
        self.lbl_edicao = ctk.CTkLabel(cartao, text="", font=self.f["pequeno"], anchor="w")
        self.lbl_edicao.pack(fill="x", padx=12, pady=(0, 10))

        # --- páginas ---------------------------------------------------------
        self.conteudo = ctk.CTkFrame(raiz, fg_color=tema.FUNDO, corner_radius=0)
        self.conteudo.pack(side="left", fill="both", expand=True)
        self.paginas: dict[str, object] = {}

        # Conversa: a janela de chat de sempre, montada dentro da aba
        quadro_chat = tk.Frame(self.conteudo, bg=_janela.FUNDO)
        self.chat = _janela.Janela(raiz, p, comandos=True, pai=quadro_chat, topo=False)
        self.chat.observador = self._evento
        self.paginas["conversa"] = quadro_chat
        raiz.protocol("WM_DELETE_WINDOW", self.ao_fechar)

        self.inicio = PaginaInicio(self)
        self.paginas["inicio"] = self.inicio.quadro
        self.abas: dict[str, Pagina] = {}
        self._construir_abas()
        self.dialogo = Dialogo(self)

        self.atualizar_textos()
        self.mostrar("conversa")
        raiz.after(INTERVALO_TELA_MS, self._ciclo)
        threading.Thread(target=self._coletar, name="nomad-dados-pc", daemon=True).start()

    # -------------------------------------------------------------- base --
    def _preparar_fundo(self) -> bool:
        """Decide o modo translúcido ANTES de criar os widgets (o jeito de desenhar os cantos vem daí)."""
        hwnd = None
        vidro = None
        if os.name == "nt":
            try:
                self.raiz.update()                 # deixa um programa como o Windhawk aplicar o vidro
            except self.tk.TclError:
                pass
            hwnd = aparencia.hwnd_da_janela(self.raiz)
            aparencia.barra_escura(hwnd)
            vidro = aparencia.vidro_atual(hwnd)
        preferencia = aparencia.ler_preferencia(RAIZ_NOMAD)
        ligado = aparencia.decidir(preferencia, bool(vidro and vidro > 1))
        if ligado:
            # cantos desenhados com círculos: os da fonte especial ficam com "dentes" sobre o vidro
            self.ctk.DrawEngine.preferred_drawing_method = "circle_shapes"
            tema.usar_fundo_translucido()
            if not (vidro and vidro > 1):
                aparencia.ligar_vidro(hwnd)
        elif preferencia == "desligado" and vidro and vidro > 1:
            aparencia.desligar_vidro(hwnd)
        return ligado

    def _icone(self) -> None:
        self._logo = None
        try:
            self._logo = self.tk.PhotoImage(master=self.raiz, file=str(RECURSOS / "logo_36.png"))
        except Exception:  # noqa: BLE001 — sem a imagem, só o nome NOMAD
            pass
        try:
            if os.name == "nt":
                self.raiz.iconbitmap(str(RECURSOS / "nomad.ico"))
            else:
                self._icone_grande = self.tk.PhotoImage(master=self.raiz, file=str(RECURSOS / "logo_256.png"))
                self.raiz.iconphoto(True, self._icone_grande)
        except Exception:  # noqa: BLE001
            pass

    def _construir_abas(self) -> None:
        """Verificar, Quarentena, Histórico e Ajustes (refeitas quando o idioma muda)."""
        antigas = dict(self.abas)
        for chave, classe in (("verificar", PaginaVerificar), ("quarentena", PaginaQuarentena),
                              ("historico", PaginaHistorico), ("ajustes", PaginaAjustes)):
            velha = antigas.get(chave)
            if velha is not None:
                velha.quadro.destroy()
            nova = classe(self)
            if velha is not None:
                nova.repetir_resultado(velha.segs)
            self.abas[chave] = nova
            self.paginas[chave] = nova.quadro

    def mostrar(self, aba: str) -> None:
        if aba == self.aba_atual:
            return
        for quadro in self.paginas.values():
            quadro.pack_forget()
        self.paginas[aba].pack(fill="both", expand=True)
        self.aba_atual = aba
        self._pintar_nav()
        if aba in self.abas:
            self.abas[aba].ao_mostrar()
        if aba == "conversa" and not (hasattr(self, "dialogo") and self.dialogo.aberto):
            try:
                self.chat.entrada.focus_set()
            except Exception:  # noqa: BLE001
                pass
        if hasattr(self, "dialogo") and self._pergunta_pendente() and not self.dialogo.aberto \
                and not (aba == "conversa" and self.dialogo.dispensada is self.chat.pergunta):
            self.dialogo.abrir(self._recentes_como_segs(), self.chat.pergunta)
        if hasattr(self, "dialogo") and self.dialogo.aberto:
            self.dialogo.quadro.lift()

    def _pintar_nav(self) -> None:
        esperando = self._pergunta_pendente()
        for chave, b in self.nav.items():
            ativo = chave == self.aba_atual
            cor_texto = "#ffffff" if ativo else tema.TEXTO_FRACO
            if chave == "conversa" and esperando and not ativo:
                cor_texto = tema.AMARELO
            b.configure(fg_color=tema.AZUL_ESCURO if ativo else "transparent", text_color=cor_texto)

    def _pergunta_pendente(self) -> bool:
        """O Nomad espera uma resposta que não é a conversa normal (Sim/Não, escolha, confirmação)."""
        pergunta = self.chat.pergunta
        return pergunta is not None and pergunta.tipo != "chat"

    def pronto_para_comando(self) -> bool:
        pergunta = self.chat.pergunta
        return pergunta is not None and pergunta.tipo == "chat" and not self.p.ocupado and self.acao is None

    def executar(self, comando: str, pagina: "Pagina") -> bool:
        """Manda um comando / ao núcleo a partir de uma aba; o resultado aparece na aba."""
        if not self.pronto_para_comando():
            pagina.aviso(T("O Nomad está ocupado. Espere ele terminar e tente de novo.",
                           "Nomad is busy. Wait for it to finish and try again."))
            return False
        self.acao = Acao(pagina, comando)
        pagina.comecar()
        self._recentes.clear()
        self.chat.enviar(comando, eco=f"[{pagina.nome}] {comando}")
        return True

    def ao_fechar(self) -> None:
        self.chat.ao_fechar()                     # pergunta antes se houver uma tarefa rodando
        if self.chat._fechando:
            self._parar_coleta.set()

    def reiniciar_agora(self) -> None:
        """Fecha este Nomad e abre de novo (para valer o fundo translúcido)."""
        global _reiniciar_depois_de_fechar
        _reiniciar_depois_de_fechar = True
        self.ao_fechar()
        if not self.chat._fechando:               # o usuário desistiu de fechar (tarefa rodando)
            _reiniciar_depois_de_fechar = False

    def pedir_reinicio(self) -> None:
        AvisoReinicio(self).abrir()

    # ------------------------------------------- o que o núcleo escreve --
    def _evento(self, ev: tuple) -> None:
        tipo = ev[0]
        if tipo == "linha":
            self._recentes.append(ev[1])
            if self.acao is not None:
                self.acao.pagina.acrescentar(ev[1])
        elif tipo == "limpar":
            self._recentes.clear()
        elif tipo == "pergunta":
            pergunta = ev[2]
            if pergunta.tipo == "chat":
                self.dialogo.fechar()
                if self.acao is not None:
                    acao, self.acao = self.acao, None
                    acao.pagina.terminar()
                    if self._reconstruir_depois:
                        self._reconstruir_depois = False
                        self._reconstruir_abas()
                self._recentes.clear()
            else:
                # Toda pergunta do Nomad (aviso, edição, confirmações...) aparece numa janelinha, em qualquer aba
                self.dialogo.abrir(list(self._recentes) + [ev[1]], pergunta)
            self._pintar_nav()
        elif tipo == "respondida":
            self.dialogo.fechar()
            self._recentes.clear()
        elif tipo == "terminou":
            self.dialogo.fechar()
            if self.acao is not None:
                self.acao.pagina.terminar()
                self.acao = None

    def _recentes_como_segs(self) -> list:
        return list(self._recentes) + ([self.chat.rotulo_pergunta] if self.chat.rotulo_pergunta else [])

    # ------------------------------------------------------------ ciclo --
    def _ciclo(self) -> None:
        try:
            if not self.raiz.winfo_exists():
                return
        except self.tk.TclError:
            return
        try:
            pergunta = self.chat.pergunta
            if pergunta is not None and pergunta.tipo == "chat" and not self._pronto:
                self._pronto = True                # o Nomad abriu: vai para o Início
                self.mostrar("inicio")
            self._pintar_nav()
            self.atualizar_textos()
            if self.aba_atual == "inicio" and self._dados is not None:
                self.inicio.atualizar(self._dados, self.p.estado())
            elif self.aba_atual in self.abas:
                self.abas[self.aba_atual].no_ciclo()
        except self.tk.TclError:
            return
        self.raiz.after(INTERVALO_TELA_MS, self._ciclo)

    def _coletar(self) -> None:
        """Tarefa separada: lê os dados do PC sem nunca mexer na janela (o Tk só é usado na tarefa principal)."""
        try:
            coletor = dados_pc.Coletor()
        except Exception:  # noqa: BLE001
            return
        while not self._parar_coleta.is_set():
            try:
                # o nome da placa e a memória de vídeo vêm do verificador quando o Nomad termina de abrir
                e = self.p.estado()
                coletor.gpu_nome_conhecido = e.get("gpu_nome") or coletor.gpu_nome_conhecido
                coletor.vram_gb = e.get("vram_gb") or coletor.vram_gb
                self._dados = coletor.coletar()
            except Exception:  # noqa: BLE001 — o painel fica com a última leitura
                pass
            self._parar_coleta.wait(INTERVALO_DADOS_S)

    # ------------------------------------------------------------ textos --
    def atualizar_textos(self) -> None:
        e = self.p.estado()
        chave = (e.get("idioma"), e.get("oficial"), e.get("edicao"), e.get("cor"), e.get("nome"), e.get("versao"))
        if chave == getattr(self, "_chave_textos", None):
            return
        self._chave_textos = chave
        nomes = {"inicio": T("Início", "Home"), "conversa": T("Conversa", "Chat"),
                 "verificar": T("Verificar", "Scan"), "quarentena": T("Quarentena", "Quarantine"),
                 "historico": T("Histórico", "History"), "ajustes": T("Ajustes", "Settings")}
        for c, b in self.nav.items():
            b.configure(text="   " + nomes[c])
        nome, versao, oficial = e["nome"], e["versao"], e["oficial"]
        self.lbl_versao.configure(text=f"{nome} {versao}")
        if oficial is None:
            rotulo, cor = T("verificando...", "checking..."), tema.TEXTO_FRACO
        else:
            rotulo = T("OFICIAL", "OFFICIAL") if oficial else T("NÃO OFICIAL", "UNOFFICIAL")
            cor = tema.VERDE if oficial else tema.VERMELHO
        self.lbl_oficial.configure(text=f"{rotulo} · {'EN' if e['idioma'] == 'en' else 'PT'}", text_color=cor)
        self.lbl_edicao.configure(text=e.get("edicao") or "", text_color=tema.COR_EDICAO.get(e.get("cor") or "",
                                                                                              tema.TEXTO_FRACO))
        self.raiz.title(f"{nome} {versao}" + (f" · {rotulo}" if oficial is not None else ""))
        if getattr(self, "_idioma_paginas", e["idioma"]) != e["idioma"]:
            if self.acao is not None:
                self._reconstruir_depois = True    # refaz as abas quando o comando terminar
            else:
                self._reconstruir_abas()
        self._idioma_paginas = e["idioma"]

    def _reconstruir_abas(self) -> None:
        atual = self.aba_atual
        self._construir_abas()
        if atual in self.abas:
            self.aba_atual = None
            self.mostrar(atual)

    # -------------------------------------------------------- ferramentas --
    def botao(self, pai, texto: str, comando, principal: bool = False, perigo: bool = False, altura: int = 40):
        ctk = self.ctk
        if principal:
            return ctk.CTkButton(pai, text=texto, command=comando, height=altura, corner_radius=12,
                                 font=self.f["medio"], fg_color=tema.AZUL, hover_color="#7A9DFF",
                                 text_color=tema.TEXTO_SOBRE_AZUL)
        return ctk.CTkButton(pai, text=texto, command=comando, height=altura, corner_radius=12, font=self.f["normal"],
                             fg_color=tema.VERMELHO_FUNDO if perigo else tema.BOTAO, hover_color=tema.BORDA,
                             border_width=1, border_color=tema.VERMELHO_BORDA if perigo else tema.BOTAO_BORDA,
                             text_color=tema.VERMELHO if perigo else tema.TEXTO)


# ===================================================================== abas --
class Pagina:
    """Base das abas que agem: título, corpo e o painel de resultado embaixo."""

    nome = ""

    def __init__(self, app: App, titulo: str, subtitulo: str, rolar: bool = False) -> None:
        ctk = app.ctk
        self.app, self.ctk = app, ctk
        self.segs: list = []                       # o que o painel de resultado mostra
        self.trabalhando = False
        self.quadro = ctk.CTkFrame(app.conteudo, fg_color=tema.FUNDO, corner_radius=0)
        cab = ctk.CTkFrame(self.quadro, fg_color="transparent")
        cab.pack(fill="x", padx=40, pady=(28, 10))
        self.cabecalho = cab
        ctk.CTkLabel(cab, text=titulo, font=app.f["titulo"], text_color=tema.TEXTO, anchor="w").pack(fill="x")
        if subtitulo:
            ctk.CTkLabel(cab, text=subtitulo, font=app.f["normal"], text_color=tema.TEXTO_FRACO, anchor="w",
                         justify="left", wraplength=820).pack(fill="x", pady=(4, 0))

        # painel de resultado (embaixo)
        self.painel = ctk.CTkFrame(self.quadro, fg_color=tema.CARTAO, corner_radius=14, border_width=1,
                                   border_color=tema.BORDA)
        self.painel.pack(side="bottom", fill="x", padx=40, pady=(8, 20))
        topo = ctk.CTkFrame(self.painel, fg_color="transparent")
        topo.pack(fill="x", padx=16, pady=(10, 0))
        self.lbl_situacao = ctk.CTkLabel(topo, text=T("Resultado", "Result"), font=app.f["medio"],
                                         text_color=tema.TEXTO_FRACO, anchor="w")
        self.lbl_situacao.pack(side="left")
        self.texto = ctk.CTkTextbox(self.painel, height=150, font=app.f["mono"], fg_color=tema.CARTAO,
                                    text_color=tema.TEXTO, wrap="word", activate_scrollbars=True, border_width=0)
        self.texto.pack(fill="x", padx=10, pady=(2, 10))
        for nome, cor in _janela.CORES.items():
            self.texto.tag_config(nome, foreground=cor)
        self.texto.insert("end", T("Escolha uma opção acima. O resultado aparece aqui.",
                                   "Pick an option above. The result appears here."), ("cinza",))
        self.texto.configure(state="disabled")

        if rolar:
            self.corpo = ctk.CTkScrollableFrame(self.quadro, fg_color=tema.FUNDO, corner_radius=0)
        else:
            self.corpo = ctk.CTkFrame(self.quadro, fg_color=tema.FUNDO, corner_radius=0)
        self.corpo.pack(fill="both", expand=True, padx=34 if rolar else 40)

    # --- painel de resultado --------------------------------------------
    def _escrever(self, funcao) -> None:
        self.texto.configure(state="normal")
        try:
            funcao()
        finally:
            self.texto.configure(state="disabled")
        self.texto.see("end")

    def acrescentar(self, segs) -> None:
        self.segs.append(segs)

        def f():
            for texto, etiquetas in segs:
                cores = tuple(e for e in etiquetas if e in _janela.CORES)
                self.texto.insert("end", texto, cores)
            self.texto.insert("end", "\n")
        self._escrever(f)

    def repetir_resultado(self, segs_antigos: list) -> None:
        if not segs_antigos:
            return
        self._escrever(lambda: self.texto.delete("1.0", "end"))
        for s in segs_antigos:
            self.acrescentar(s)

    def aviso(self, texto: str) -> None:
        self.lbl_situacao.configure(text=texto, text_color=tema.AMARELO)

    def comecar(self) -> None:
        self.trabalhando = True
        self.segs = []
        self._escrever(lambda: self.texto.delete("1.0", "end"))
        self.lbl_situacao.configure(text=T("Trabalhando...", "Working..."), text_color=tema.AZUL_CLARO)

    def terminar(self) -> None:
        self.trabalhando = False
        self.lbl_situacao.configure(text=T("Resultado", "Result"), text_color=tema.TEXTO_FRACO)
        self.recarregar()

    # --- para as abas ------------------------------------------------------
    def pedir(self, comando: str) -> None:
        self.app.executar(comando, self)

    def ao_mostrar(self) -> None:
        self.recarregar()

    def recarregar(self) -> None:
        pass

    def no_ciclo(self) -> None:
        pass

    def limpar_corpo(self) -> None:
        for w in self.corpo.winfo_children():
            w.destroy()


class PaginaVerificar(Pagina):
    def __init__(self, app: App) -> None:
        self.nome = T("Verificar", "Scan")
        super().__init__(app, T("Verificar", "Scan"),
                         T("Verificações que só leem o PC. Nada é apagado nem encerrado sem você confirmar. "
                           "A verificação completa com antivírus chega numa próxima versão.",
                           "Checks that only read the PC. Nothing is deleted or stopped without your confirmation. "
                           "The full antivirus scan comes in a later version."))
        ctk = app.ctk
        grade = ctk.CTkFrame(self.corpo, fg_color="transparent")
        grade.pack(fill="x", pady=(6, 0))
        grade.grid_columnconfigure((0, 1, 2), weight=1, uniform="v")
        for i, (titulo, texto, comando) in enumerate((
                (T("Mineradoras", "Crypto miners"),
                 T("Observa os processos por alguns segundos procurando quem usa o PC para minerar criptomoeda.",
                   "Watches processes for a few seconds looking for crypto mining."), "/procurar mineradoras"),
                (T("Sinais de ransomware", "Ransomware signs"),
                 T("Procura muitos arquivos mudados de repente, extensões estranhas e pedidos de resgate.",
                   "Looks for many files changed at once, strange extensions and ransom notes."),
                 "/procurar ransomware"),
                (T("Processos pesados", "Heavy processes"),
                 T("Os 15 processos que mais usam o processador, com assinatura e sinais suspeitos.",
                   "The 15 processes using the most CPU, with signature and suspicious signs."),
                 "/procurar processos"))):
            c = ctk.CTkFrame(grade, fg_color=tema.CARTAO, corner_radius=16, border_width=1, border_color=tema.BORDA)
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0 if i == 2 else 8))
            ctk.CTkLabel(c, text=titulo, font=app.f["medio"], text_color=tema.TEXTO, anchor="w").pack(
                fill="x", padx=18, pady=(16, 4))
            ctk.CTkLabel(c, text=texto, font=app.f["pequeno"], text_color=tema.TEXTO_FRACO, anchor="w",
                         justify="left", wraplength=250).pack(fill="x", padx=18)
            app.botao(c, T("Procurar", "Search"), lambda cmd=comando: self.pedir(cmd), principal=True).pack(
                fill="x", padx=18, pady=16)
        self.painel.pack_configure(fill="both", expand=True)
        self.texto.configure(height=300)


class PaginaQuarentena(Pagina):
    def __init__(self, app: App) -> None:
        self.nome = T("Quarentena", "Quarantine")
        super().__init__(app, T("Quarentena", "Quarantine"),
                         T("Arquivos isolados pelo Nomad. Aqui eles não conseguem rodar. Restaurar e Apagar pedem "
                           "confirmação.", "Files isolated by Nomad. Here they cannot run. Restore and Delete ask "
                           "for confirmation."), rolar=True)
        self._assinatura = None

    def recarregar(self) -> None:
        itens = self._itens()
        assinatura = tuple((i.get("id"), i.get("estado")) for i in itens)
        if assinatura == self._assinatura:
            return
        self._assinatura = assinatura
        self.limpar_corpo()
        ctk, app = self.ctk, self.app
        isolados = [i for i in itens if i.get("estado") == "isolado"]
        if not isolados:
            ctk.CTkLabel(self.corpo, text=T("A quarentena está vazia.", "The quarantine is empty."),
                         font=app.f["normal"], text_color=tema.TEXTO_FRACO, anchor="w").pack(fill="x", pady=10)
            return
        pc_id = app.p.estado().get("pc_id")
        # arquivos de uma pasta isolada inteira aparecem juntos, num cartão da pasta
        cartoes: list[tuple[str, list[dict]]] = []
        por_grupo: dict[str, list[dict]] = {}
        for item in isolados:
            grupo = item.get("grupo_pasta")
            if grupo:
                if grupo not in por_grupo:
                    por_grupo[grupo] = []
                    cartoes.append((str(grupo), por_grupo[grupo]))
                por_grupo[grupo].append(item)
            else:
                cartoes.append((str(item.get("id", "")), [item]))
        for id_cartao, lista in reversed(cartoes):
            item = lista[0]
            pasta = bool(item.get("grupo_pasta"))
            c = ctk.CTkFrame(self.corpo, fg_color=tema.CARTAO, corner_radius=14, border_width=1,
                             border_color=tema.BORDA)
            c.pack(fill="x", pady=5, padx=6)
            info = ctk.CTkFrame(c, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True, padx=16, pady=12)
            origem = str(item.get("pasta") if pasta else item.get("origem", ""))
            nome = PureWindowsPath(origem).name or origem
            titulo = (T("Pasta ", "Folder ") + nome + f"  ·  {len(lista)} " + T("arquivo(s)", "file(s)")) if pasta \
                else nome
            ctk.CTkLabel(info, text=titulo, font=app.f["medio"], text_color=tema.TEXTO, anchor="w").pack(fill="x")
            ctk.CTkLabel(info, text=origem, font=app.f["mono"], text_color=tema.TEXTO_APAGADO, anchor="w",
                         justify="left", wraplength=600).pack(fill="x")
            tamanho = sum(int(i.get("tamanho") or 0) for i in lista)
            detalhes = f"{_data(item.get('data'))} · {_tamanho(tamanho)}"
            if not pasta:
                detalhes += f" · SHA-256 {str(item.get('sha256', ''))[:16]}…"
            outro_pc = pc_id and item.get("pc_id") != pc_id
            if outro_pc:
                detalhes += T(" · isolado em OUTRO PC", " · isolated on ANOTHER PC")
            ctk.CTkLabel(info, text=detalhes, font=app.f["pequeno"], text_color=tema.TEXTO_FRACO, anchor="w").pack(
                fill="x")
            if _ID_SEGURO.match(id_cartao) and not outro_pc:
                app.botao(c, T("Apagar", "Delete"), lambda i=id_cartao: self.pedir(f"/quarentena apagar {i}"),
                          perigo=True).pack(side="right", padx=(0, 14))
                rotulo = T("Restaurar a pasta", "Restore folder") if pasta else T("Restaurar", "Restore")
                app.botao(c, rotulo, lambda i=id_cartao: self.pedir(f"/quarentena restaurar {i}")
                          ).pack(side="right", padx=(0, 8))
                app.botao(c, T("Analisar", "Analyze"), lambda l=lista: self.analisar(l)).pack(
                    side="right", padx=(0, 8))

    def analisar(self, lista: list[dict]) -> None:
        """Pede à IA, na Conversa, para ler (quarentena.ler) e explicar se parece perigoso."""
        app = self.app
        if app.p.estado().get("ia") != "pronto":
            self.aviso(T("A IA não está pronta (ou esta edição não tem IA).",
                         "The AI is not ready (or this edition has no AI)."))
            return
        if not app.pronto_para_comando():
            self.aviso(T("O Nomad está ocupado. Espere ele terminar e tente de novo.",
                         "Nomad is busy. Wait for it to finish and try again."))
            return
        ids = [str(i.get("id")) for i in lista if _ID_SEGURO.match(str(i.get("id", "")))][:10]
        nomes = ", ".join(PureWindowsPath(str(i.get("origem", ""))).name for i in lista[:10])
        grupo = str(lista[0].get("grupo_pasta") or "")
        pasta = (T(f" Eles são da pasta {PureWindowsPath(str(lista[0].get('pasta'))).name} (id da PASTA: {grupo}).",
                   f" They are from the folder {PureWindowsPath(str(lista[0].get('pasta'))).name} (FOLDER id: "
                   f"{grupo}).") if grupo and _ID_SEGURO.match(grupo) else "")
        pedido = T(f"Analise o que está na quarentena (ids {', '.join(ids)}; {nomes}).{pasta} Leia cada um com "
                   "quarentena.ler e diga, curto, se parece perigoso e por quê.",
                   f"Analyze what is in quarantine (ids {', '.join(ids)}; {nomes}).{pasta} Read each one with "
                   "quarentena.ler and say, briefly, whether it looks dangerous and why.")
        app.mostrar("conversa")
        app.chat.enviar(pedido)

    def _itens(self) -> list[dict]:
        e = self.app.p.estado()
        pasta = e.get("pasta_quarentena")
        if not pasta:
            return []
        from .ferramentas.quarentena import Quarentena   # só lê o índice
        return Quarentena(Path(pasta), str(e.get("pc_id") or ""), "").itens()


class PaginaHistorico(Pagina):
    def __init__(self, app: App) -> None:
        self.nome = T("Histórico", "History")
        super().__init__(app, T("Histórico", "History"),
                         T("Tudo o que o Nomad mudou neste PC. Desfazer também passa pelo porteiro e pede "
                           "confirmação.", "Everything Nomad changed on this PC. Undo also goes through the "
                           "gatekeeper and asks for confirmation."), rolar=True)
        self._assinatura = None

    def recarregar(self) -> None:
        entradas = self._entradas()
        assinatura = tuple((e.id, e.desfeito) for e in entradas)
        if assinatura == self._assinatura:
            return
        self._assinatura = assinatura
        self.limpar_corpo()
        ctk, app = self.ctk, self.app
        if not entradas:
            ctk.CTkLabel(self.corpo, text=T("Nenhuma ação que muda arquivos foi feita ainda neste PC.",
                                            "No action that changes files has been done on this PC yet."),
                         font=app.f["normal"], text_color=tema.TEXTO_FRACO, anchor="w").pack(fill="x", pady=10)
            return
        grupos: dict[str, list] = {}
        for e in entradas:
            grupos.setdefault(e.grupo, []).append(e)
        for grupo, lista in reversed(list(grupos.items())):
            c = ctk.CTkFrame(self.corpo, fg_color=tema.CARTAO, corner_radius=14, border_width=1,
                             border_color=tema.BORDA)
            c.pack(fill="x", pady=5, padx=6)
            topo = ctk.CTkFrame(c, fg_color="transparent")
            topo.pack(fill="x", padx=16, pady=(12, 4))
            pendentes = [e for e in lista if not e.desfeito]
            titulo = T("Ações feitas por você", "Actions done by you") if grupo == "manual" else \
                T("Pedido de ", "Request of ") + _data(lista[0].data)
            ctk.CTkLabel(topo, text=titulo, font=app.f["medio"], text_color=tema.TEXTO, anchor="w").pack(side="left")
            ctk.CTkLabel(topo, text=f"  ·  {len(lista)} " + T("ação(ões)", "action(s)"), font=app.f["pequeno"],
                         text_color=tema.TEXTO_FRACO).pack(side="left")
            if len(pendentes) > 1 and grupo != "manual" and _ID_SEGURO.match(grupo):
                app.botao(topo, T("Desfazer o pedido inteiro", "Undo the whole request"),
                          lambda g=grupo: self.pedir(f"/historico pedido {g}"), altura=32).pack(side="right")
            for e in reversed(lista):
                linha = ctk.CTkFrame(c, fg_color=tema.FUNDO_ENTRADA, corner_radius=10)
                linha.pack(fill="x", padx=12, pady=3)
                ctk.CTkLabel(linha, text=_data(e.data)[-5:], font=app.f["pequeno"], text_color=tema.TEXTO_FRACO,
                             width=50).pack(side="left", padx=(10, 4), pady=8)
                ctk.CTkLabel(linha, text=e.resumo, font=app.f["normal"], anchor="w", justify="left", wraplength=560,
                             text_color=tema.TEXTO_APAGADO if e.desfeito else tema.TEXTO).pack(
                    side="left", fill="x", expand=True)
                if e.desfeito:
                    ctk.CTkLabel(linha, text=T("desfeito", "undone"), font=app.f["pequeno"],
                                 text_color=tema.TEXTO_APAGADO).pack(side="right", padx=12)
                elif _ID_SEGURO.match(e.id):
                    app.botao(linha, T("Desfazer", "Undo"), lambda i=e.id: self.pedir(f"/historico desfazer {i}"),
                              altura=30).pack(side="right", padx=8, pady=4)
            ctk.CTkFrame(c, fg_color="transparent", height=6).pack()

    def _entradas(self) -> list:
        arquivo = self.app.p.estado().get("arquivo_historico")
        if not arquivo:
            return []
        from .historico import Historico                 # só lê o arquivo
        return Historico(Path(arquivo)).entradas()[-60:]


class PaginaAjustes(Pagina):
    def __init__(self, app: App) -> None:
        self.nome = T("Ajustes", "Settings")
        super().__init__(app, T("Ajustes", "Settings"), "", rolar=True)
        ctk = app.ctk
        self.texto.configure(height=90)
        corpo = self.corpo

        _secao(app, corpo, T("EDIÇÕES", "EDITIONS"))
        edicoes = ctk.CTkFrame(corpo, fg_color=tema.CARTAO, corner_radius=12, border_width=1, border_color=tema.BORDA)
        edicoes.pack(fill="x", padx=6, pady=(0, 6))
        for cor, nome, pt, en in ((tema.AZUL, "Nomad", "IA completa e mais inteligente. Para PCs bons (6 GB de "
                                   "vídeo ou 16 GB de RAM).", "Full, smarter AI. For good PCs (6 GB of video "
                                   "memory or 16 GB of RAM)."),
                                  (tema.VERDE, "nomad-L", "IA mais leve e rápida. Para PCs mais simples (8 GB de "
                                   "RAM).", "Lighter, faster AI. For simpler PCs (8 GB of RAM)."),
                                  (tema.VERMELHO, "nomad-0", "Sem IA. Modo de emergência: verificações e correções "
                                   "por botões.", "No AI. Emergency mode: checks and fixes with buttons.")):
            linha = ctk.CTkFrame(edicoes, fg_color="transparent")
            linha.pack(fill="x", padx=14, pady=3)
            ctk.CTkLabel(linha, text=nome, width=80, anchor="w", font=app.f["medio"], text_color=cor).pack(
                side="left")
            ctk.CTkLabel(linha, text=T(pt, en), anchor="w", font=app.f["normal"], text_color=tema.TEXTO).pack(
                side="left", fill="x")
        app.botao(corpo, T("Trocar a edição", "Change edition"), lambda: self.pedir("/versao")).pack(
            anchor="w", padx=6, pady=(2, 10))

        _secao(app, corpo, T("PREFERÊNCIAS", "PREFERENCES"))
        self.seletores: dict[str, tuple] = {}
        self._linha_escolha("idioma", T("Idioma", "Language"), T("A IA responde no idioma escolhido.",
                                                                 "The AI answers in the chosen language."),
                            (("Português", "/idioma pt", "pt"), ("English", "/idioma en", "en")))
        self._linha_escolha("modo", T("Jeito de explicar", "Explanations"),
                            T("Leigo: simples, com exemplos. Técnico: processos, IPs e hashes.",
                              "Simple: plain words. Technical: processes, IPs and hashes."),
                            ((T("Leigo", "Simple"), "/modo leigo", "leigo"),
                             (T("Técnico", "Technical"), "/modo tecnico", "tecnico")))
        self._linha_escolha("som", T("Sons de aviso", "Alert sounds"),
                            T("Um som quando o Nomad pede confirmação ou termina.",
                              "A sound when Nomad asks for confirmation or finishes."),
                            ((T("Ligados", "On"), "/som ligar", True), (T("Desligados", "Off"), "/som desligar", False)))
        self._linha_escolha("fundo", T("Fundo translúcido", "Translucent background"),
                            T("Windows 11 (ex.: com o Windhawk). Vale quando o Nomad abrir de novo.",
                              "Windows 11 (e.g. with Windhawk). Takes effect when Nomad opens again."),
                            ((T("Ligado", "On"), "/fundo ligado", "ligado"),
                             (T("Desligado", "Off"), "/fundo desligado", "desligado")))

        _secao(app, corpo, T("MANUTENÇÃO", "MAINTENANCE"))
        grade = ctk.CTkFrame(corpo, fg_color="transparent")
        grade.pack(fill="x", padx=6)
        botoes = ((T("Atualizar o Nomad", "Update Nomad"), "/atualizar"),
                  (T("Baixar a IA", "Download the AI"), "/baixar"),
                  (T("Modelos de IA", "AI models"), "/modelo"),
                  (T("Status completo", "Full status"), "/status"),
                  (T("Registros deste PC", "This PC's logs"), "/logs"),
                  (T("Ajuda", "Help"), "/ajuda"))
        for i, (rotulo, comando) in enumerate(botoes):
            app.botao(grade, rotulo, lambda c=comando: self.pedir(c), principal=comando == "/atualizar").grid(
                row=i // 3, column=i % 3, sticky="ew", padx=(0, 10), pady=5)
        grade.grid_columnconfigure((0, 1, 2), weight=1, uniform="a")
        ctk.CTkLabel(corpo, text="Created by: brunovrl08", font=app.f["pequeno"], text_color=tema.TEXTO_APAGADO,
                     anchor="w").pack(fill="x", padx=6, pady=(12, 6))

    def _linha_escolha(self, chave: str, titulo: str, texto: str, opcoes: tuple) -> None:
        ctk, app = self.ctk, self.app
        linha = ctk.CTkFrame(self.corpo, fg_color="transparent")
        linha.pack(fill="x", padx=6, pady=6)
        esq = ctk.CTkFrame(linha, fg_color="transparent")
        esq.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(esq, text=titulo, font=app.f["medio"], text_color=tema.TEXTO, anchor="w").pack(fill="x")
        ctk.CTkLabel(esq, text=texto, font=app.f["pequeno"], text_color=tema.TEXTO_FRACO, anchor="w").pack(fill="x")
        rotulos = [o[0] for o in opcoes]
        seg = ctk.CTkSegmentedButton(linha, values=rotulos, font=app.f["normal"], height=34,
                                     selected_color=tema.AZUL, selected_hover_color="#7A9DFF",
                                     unselected_color=tema.BOTAO, unselected_hover_color=tema.BORDA,
                                     text_color=tema.TEXTO, fg_color=tema.BOTAO,
                                     command=lambda r, ch=chave: self._escolheu(ch, r))
        seg.pack(side="right")
        self.seletores[chave] = (seg, opcoes)

    def _escolheu(self, chave: str, rotulo: str) -> None:
        seg, opcoes = self.seletores[chave]
        opcao = next((o for o in opcoes if o[0] == rotulo), None)
        if opcao is None or not self.app.executar(opcao[1], self):
            self.no_ciclo(forcar=True)             # volta a mostrar a escolha que vale
            return
        # o fundo só muda quando o Nomad abre: se a escolha é diferente do que está valendo, oferece reiniciar
        self._fundo_pedido = opcao[2] if chave == "fundo" else None

    def terminar(self) -> None:
        super().terminar()
        pedido, self._fundo_pedido = getattr(self, "_fundo_pedido", None), None
        if pedido is not None and (pedido == "ligado") != self.app.translucido:
            self.app.pedir_reinicio()

    def no_ciclo(self, forcar: bool = False) -> None:
        if self.trabalhando and not forcar:
            return
        e = self.app.p.estado()
        # sem escolha guardada, mostra o que está valendo agora nesta janela
        fundo = e.get("fundo") or ("ligado" if self.app.translucido else "desligado")
        atuais = {"idioma": e.get("idioma"), "modo": e.get("modo"), "som": e.get("som"), "fundo": fundo}
        for chave, (seg, opcoes) in self.seletores.items():
            rotulo = next((o[0] for o in opcoes if o[2] == atuais.get(chave)), None)
            if rotulo is not None and seg.get() != rotulo:
                seg.set(rotulo)

    def ao_mostrar(self) -> None:
        self.no_ciclo(forcar=True)


def _secao(app: App, pai, texto: str) -> None:
    app.ctk.CTkLabel(pai, text=texto, font=app.f["pequeno"], text_color=tema.TEXTO_FRACO, anchor="w").pack(
        fill="x", padx=6, pady=(12, 6))


def _data(iso) -> str:
    """'2026-12-12T19:45:10-03:00' → '12/12 19:45'."""
    try:
        d = datetime.fromisoformat(str(iso))
        return d.strftime("%d/%m %H:%M")
    except (TypeError, ValueError):
        return "?"


def _tamanho(n) -> str:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "?"
    for unidade in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unidade == "GB":
            texto = f"{n:.0f} {unidade}" if unidade == "bytes" else f"{n:.1f} {unidade}"
            return texto if ingles() else texto.replace(".", ",")
        n /= 1024
    return "?"


# ============================================================ confirmação --
class Dialogo:
    """Janelinha por cima do aplicativo quando o Nomad pede uma resposta.

    Mostra um título e um resumo curto (ponte.descrever) no lugar do texto da conversa, e só
    botões. O campo de texto aparece apenas quando a resposta precisa ser digitada: as
    confirmações fortes (CONCORDO, ATUALIZAR, o número de itens...) e as perguntas abertas
    (um link, um caminho). Sem descrição, o resumo é montado das últimas linhas, sem o banner.
    """

    def __init__(self, app: App) -> None:
        ctk = app.ctk
        self.app = app
        self.aberto = False
        self.dispensada = None             # pergunta que o usuário preferiu responder na Conversa
        self.f_titulo = _fonte(ctk, 22, True)
        self.f_texto = _fonte(ctk, 16)
        self.f_botao = _fonte(ctk, 16, True)
        self.quadro = ctk.CTkFrame(app.conteudo, fg_color=tema.CARTAO, corner_radius=18, border_width=2,
                                   border_color=tema.AMARELO, width=680)
        self.lbl_titulo = ctk.CTkLabel(self.quadro, text="", font=self.f_titulo, text_color=tema.TEXTO,
                                       anchor="w", justify="left", wraplength=620)
        self.lbl_titulo.pack(fill="x", padx=28, pady=(24, 8))
        self.lbl_texto = ctk.CTkLabel(self.quadro, text="", font=self.f_texto, text_color=tema.TEXTO_FRACO,
                                      anchor="w", justify="left", wraplength=620)
        self.lbl_texto.pack(fill="x", padx=28)
        self.botoes = ctk.CTkFrame(self.quadro, fg_color="transparent")
        self.botoes.pack(fill="x", padx=28, pady=(20, 0))
        self.linha_texto = ctk.CTkFrame(self.quadro, fg_color="transparent")
        self.entrada = ctk.CTkEntry(self.linha_texto, font=self.f_texto, height=44, fg_color=tema.FUNDO_ENTRADA,
                                    border_color=tema.BOTAO_BORDA, text_color=tema.TEXTO)
        self.entrada.pack(side="left", fill="x", expand=True)
        self.entrada.bind("<Return>", lambda _e: self.enviar_digitado())
        self.btn_enviar = ctk.CTkButton(self.linha_texto, text="", command=self.enviar_digitado, height=44,
                                        corner_radius=12, font=self.f_botao, fg_color=tema.AZUL,
                                        hover_color="#7A9DFF", text_color=tema.TEXTO_SOBRE_AZUL)
        self.btn_enviar.pack(side="left", padx=(10, 0))
        self.lbl_dica = ctk.CTkLabel(self.quadro, text="", font=app.f["pequeno"], text_color=tema.TEXTO_APAGADO,
                                     anchor="w")
        self.btn_conversa = ctk.CTkButton(self.quadro, text="", command=self.ver_na_conversa, height=30,
                                          fg_color="transparent", hover_color=tema.BOTAO, font=app.f["pequeno"],
                                          text_color=tema.TEXTO_APAGADO)

    # --- texto curto ------------------------------------------------------
    @staticmethod
    def resumo_automatico(linhas: list, rotulo_segs) -> tuple[str, list[str]]:
        """Sem descrição do núcleo: a pergunta limpa vira o título; até 3 linhas antes dela, o texto."""
        def texto(segs) -> str:
            return "".join(t for t, _e in segs).strip()
        pergunta = texto(rotulo_segs) if rotulo_segs else ""
        pergunta = re.sub(r"\[[0-9A-Za-z]\]\s+[^\[]+", "", pergunta)                 # opções viram botões
        pergunta = re.sub(r"\[(?:S/N|Y/N)\]|\((?:Enter[^)]*)\)|Digite \"sim\" para confirmar:|"
                          r"Type \"yes\" to confirm:", "", pergunta, flags=re.IGNORECASE)
        pergunta = " ".join(pergunta.split()).strip(" :")
        uteis = []
        for segs in linhas:
            t = texto(segs)
            if not t or any(c in t for c in "█╗╔╝╚═║") or re.fullmatch(r"[\s_|/\\()`'.,-]+", t) \
                    or t.startswith("Created by"):
                continue
            uteis.append(" ".join(t.split()))
        return pergunta, uteis[-3:]

    def abrir(self, linhas: list, pergunta: ponte.Pergunta) -> None:
        app = self.app
        rotulo = linhas[-1] if linhas else None
        if pergunta.titulo:
            titulo, corpo = pergunta.titulo, list(pergunta.resumo)
        else:
            titulo, corpo = self.resumo_automatico(linhas[:-1], rotulo)
            titulo = titulo or T("O Nomad precisa da sua resposta", "Nomad needs your answer")
        self.lbl_titulo.configure(text=titulo)
        self.lbl_texto.configure(text="\n".join(corpo))
        for w in self.botoes.winfo_children():
            w.destroy()
        if pergunta.seletor:
            rotulo_sel = T("Escolher pasta...", "Choose folder...") if pergunta.seletor == "pasta" \
                else T("Escolher arquivo...", "Choose file...")
            self._botao(rotulo_sel, lambda t=pergunta.seletor: app.chat.escolher_caminho(t), None)
        for b in pergunta.botoes:
            self._botao(b.rotulo, lambda r=b.resposta, t=b.rotulo: app.chat.enviar(r, eco=t), b.cor)
        precisa_digitar = not pergunta.botoes and pergunta.tipo in ("digitado", "texto")
        self.linha_texto.pack_forget()
        self.lbl_dica.pack_forget()
        self.btn_conversa.pack_forget()
        self.entrada.delete(0, "end")
        if precisa_digitar:
            self.btn_enviar.configure(text=T("Confirmar", "Confirm") if pergunta.tipo == "digitado"
                                      else T("Enviar", "Send"))
            self.linha_texto.pack(fill="x", padx=28, pady=(16, 0))
            if pergunta.tipo == "digitado":
                self.lbl_dica.configure(text=T("Confirmação forte: digite exatamente o que foi pedido.",
                                               "Strong confirmation: type exactly what was asked."))
                self.lbl_dica.pack(fill="x", padx=28, pady=(6, 0))
        self.btn_conversa.configure(text=T("Ver na Conversa", "Open in Chat"))
        self.btn_conversa.pack(anchor="e", padx=20, pady=(10, 14))
        self.quadro.place(relx=0.5, rely=0.5, anchor="center")
        self.quadro.lift()
        self.aberto = True
        if precisa_digitar:
            self.entrada.focus_set()

    def _botao(self, rotulo: str, comando, cor: str | None) -> None:
        ctk = self.app.ctk
        principal = cor in ("verde", "azul", "ciano")
        perigo = cor == "vermelho"
        b = ctk.CTkButton(self.botoes, text=rotulo, command=comando, height=48, corner_radius=12, font=self.f_botao,
                          fg_color=tema.AZUL if principal else (tema.VERMELHO_FUNDO if perigo else tema.BOTAO),
                          hover_color="#7A9DFF" if principal else tema.BORDA, border_width=0 if principal else 1,
                          border_color=tema.VERMELHO_BORDA if perigo else tema.BOTAO_BORDA,
                          text_color=tema.TEXTO_SOBRE_AZUL if principal else (tema.VERMELHO if perigo else tema.TEXTO))
        b.pack(side="left", padx=(0, 10), ipadx=12)

    def ver_na_conversa(self) -> None:
        """Esconde a janelinha para ler a Conversa; a pergunta continua esperando lá, com os botões dela.
        Em outra aba, a janelinha volta."""
        self.dispensada = self.app.chat.pergunta
        self.fechar()
        self.app.mostrar("conversa")

    def enviar_digitado(self) -> None:
        texto = self.entrada.get()
        self.entrada.delete(0, "end")
        self.app.chat.enviar(texto, eco=texto)

    def fechar(self) -> None:
        if self.aberto:
            self.quadro.place_forget()
            self.aberto = False


class AvisoReinicio:
    """Aviso por cima da aba: a mudança só vale ao abrir de novo. Reiniciar agora ou deixar para depois."""

    def __init__(self, app: App) -> None:
        ctk = app.ctk
        self.app = app
        self.quadro = ctk.CTkFrame(app.conteudo, fg_color=tema.CARTAO, corner_radius=18, border_width=2,
                                   border_color=tema.AZUL)
        ctk.CTkLabel(self.quadro, text=T("Reinicie para aplicar", "Restart to apply"), font=app.f["medio"],
                     text_color=tema.AZUL_CLARO, anchor="w").pack(fill="x", padx=22, pady=(18, 6))
        ctk.CTkLabel(self.quadro, text=T("O fundo translúcido só muda quando o Nomad abre de novo. Reiniciar fecha "
                                         "e abre o Nomad (a IA carrega outra vez).",
                                         "The translucent background only changes when Nomad opens again. Restarting "
                                         "closes and reopens Nomad (the AI loads again)."),
                     font=app.f["normal"], text_color=tema.TEXTO, anchor="w", justify="left", wraplength=520).pack(
            fill="x", padx=22)
        linha = ctk.CTkFrame(self.quadro, fg_color="transparent")
        linha.pack(fill="x", padx=22, pady=(16, 18))
        self.btn_agora = app.botao(linha, T("Reiniciar agora", "Restart now"), self._agora, principal=True)
        self.btn_agora.pack(side="left")
        self.btn_depois = app.botao(linha, T("Deixar para depois", "Later"), self.fechar)
        self.btn_depois.pack(side="left", padx=(10, 0))

    def abrir(self) -> None:
        self.quadro.place(relx=0.5, rely=0.5, anchor="center")
        self.quadro.lift()

    def fechar(self) -> None:
        self.quadro.destroy()

    def _agora(self) -> None:
        self.fechar()
        self.app.reiniciar_agora()


# ================================================================= Início --
class PaginaInicio:
    """Tela Início: os dados do PC em cartões. Só mostra; não muda nada."""

    def __init__(self, app: App) -> None:
        ctk = app.ctk
        self.app = app
        self.quadro = ctk.CTkFrame(app.conteudo, fg_color=tema.FUNDO, corner_radius=0)
        corpo = ctk.CTkFrame(self.quadro, fg_color="transparent")
        corpo.pack(fill="both", expand=True, padx=40, pady=28)

        cab = ctk.CTkFrame(corpo, fg_color="transparent")
        cab.pack(fill="x")
        esq = ctk.CTkFrame(cab, fg_color="transparent")
        esq.pack(side="left", fill="x", expand=True)
        self.lbl_ola = ctk.CTkLabel(esq, text="", font=app.f["titulo"], text_color=tema.TEXTO, anchor="w")
        self.lbl_ola.pack(fill="x")
        self.lbl_sub = ctk.CTkLabel(esq, text="", font=app.f["normal"], text_color=tema.TEXTO_FRACO, anchor="w")
        self.lbl_sub.pack(fill="x")
        self.lbl_ia = ctk.CTkLabel(cab, text="", font=app.f["pequeno"], corner_radius=14, height=30,
                                   fg_color=tema.CARTAO, text_color=tema.TEXTO_FRACO)
        self.lbl_ia.pack(side="right", ipadx=10)

        # faixa: o estado do próprio Nomad (nunca inventa uma verificação que não foi feita)
        self.faixa = ctk.CTkFrame(corpo, corner_radius=16, border_width=1)
        self.faixa.pack(fill="x", pady=(18, 16))
        texto_faixa = ctk.CTkFrame(self.faixa, fg_color="transparent")
        texto_faixa.pack(side="left", fill="x", expand=True, padx=24, pady=16)
        self.lbl_faixa = ctk.CTkLabel(texto_faixa, text="", font=app.f["grande"], anchor="w")
        self.lbl_faixa.pack(fill="x")
        self.lbl_faixa_sub = ctk.CTkLabel(texto_faixa, text="", font=app.f["normal"], anchor="w", justify="left")
        self.lbl_faixa_sub.pack(fill="x")
        self.btn_verificar = app.botao(self.faixa, "", lambda: app.mostrar("verificar"), principal=True)
        self.btn_verificar.pack(side="right", padx=24)

        grade = ctk.CTkFrame(corpo, fg_color="transparent")
        grade.pack(fill="x")
        grade.grid_columnconfigure((0, 1), weight=1, uniform="m")
        self.medidores = {}
        for i, chave in enumerate(("cpu", "gpu", "ram", "disco")):
            m = Medidor(app, grade)
            m.quadro.grid(row=i // 2, column=i % 2, sticky="ew", padx=(0 if i % 2 == 0 else 8, 8 if i % 2 == 0 else 0),
                          pady=8)
            self.medidores[chave] = m

        self.lista = ctk.CTkFrame(corpo, fg_color=tema.CARTAO, corner_radius=16, border_width=1,
                                  border_color=tema.BORDA)
        self.lista.pack(fill="x", pady=(10, 0))
        self.linhas = {}
        for chave in ("sistema", "ligado", "rede", "processos", "quarentena"):
            linha = ctk.CTkFrame(self.lista, fg_color="transparent")
            linha.pack(fill="x", padx=20, pady=5)
            rot = ctk.CTkLabel(linha, text="", font=app.f["normal"], text_color=tema.TEXTO_FRACO, anchor="w")
            rot.pack(side="left")
            val = ctk.CTkLabel(linha, text="—", font=app.f["normal"], text_color=tema.TEXTO, anchor="e")
            val.pack(side="right")
            self.linhas[chave] = (rot, val)

    def atualizar(self, d: dados_pc.DadosPC, e: dict) -> None:
        en = ingles()
        hora = datetime.now().hour
        self.lbl_ola.configure(text=T("Bom dia", "Good morning") if 5 <= hora < 12 else
                               T("Boa tarde", "Good afternoon") if 12 <= hora < 18 else T("Boa noite", "Good evening"))
        ia = e.get("ia")
        textos_ia = {"pronto": (T("IA pronta", "AI ready"), tema.VERDE),
                     "carregando": (T("IA carregando...", "AI loading..."), tema.AMARELO),
                     "falhou": (T("IA falhou", "AI failed"), tema.VERMELHO),
                     "sem_ia": (T("Sem IA", "No AI"), tema.TEXTO_FRACO)}
        texto_ia, cor_ia = textos_ia.get(ia or "", (T("IA parada", "AI stopped"), tema.TEXTO_FRACO))
        self.lbl_ia.configure(text="●  " + texto_ia, text_color=cor_ia)
        self.lbl_sub.configure(text=T("Edição ", "Edition ") + (e.get("edicao") or "Nomad"))

        oficial = e.get("oficial")
        if oficial:
            self.faixa.configure(fg_color=tema.VERDE_FUNDO, border_color=tema.VERDE_BORDA)
            self.lbl_faixa.configure(text=T("O Nomad está íntegro e é OFICIAL", "Nomad is intact and OFFICIAL"),
                                     text_color=tema.VERDE_CLARO)
        else:
            self.faixa.configure(fg_color=tema.VERMELHO_FUNDO, border_color=tema.VERMELHO_BORDA)
            self.lbl_faixa.configure(text=T("Esta cópia do Nomad NÃO é oficial", "This copy of Nomad is NOT official"),
                                     text_color=tema.VERMELHO)
        self.lbl_faixa_sub.configure(
            text=T("Procure mineradoras, sinais de ransomware e processos pesados na aba Verificar.",
                   "Look for crypto miners, ransomware signs and heavy processes in the Scan tab."),
            text_color=tema.TEXTO_FRACO)
        self.btn_verificar.configure(text=T("Verificar", "Scan"))

        nd = T("não detectado", "not detected")
        nucleos = f" · {d.nucleos} " + T("núcleos", "cores") if d.nucleos else ""
        self.medidores["cpu"].mostrar(T("Processador", "Processor"),
                                      f"{d.cpu.fracao * 100:.0f}%" if d.cpu.fracao is not None else "—",
                                      d.cpu.fracao, (d.cpu_nome or nd) + nucleos)
        if d.gpu.usado is not None and d.gpu.total:
            det_gpu = f"{d.gpu_nome or ''} · " + dados_pc.gb(d.gpu.usado, en).replace(" GB", "") + T(" de ", " of ") \
                + dados_pc.gb(d.gpu.total, en) + T(" usados", " used")
        else:
            det_gpu = (d.gpu_nome or nd) + T(" · uso não detectado", " · usage not detected")
        self.medidores["gpu"].mostrar(T("Placa de vídeo", "Graphics card"),
                                      f"{d.gpu_uso * 100:.0f}%" if d.gpu_uso is not None else "—", d.gpu_uso,
                                      det_gpu.strip(" ·"))
        livre_ram = (d.ram.total - d.ram.usado) if d.ram.total and d.ram.usado is not None else None
        self.medidores["ram"].mostrar(T("Memória RAM", "Memory (RAM)"), dados_pc.gb(d.ram.usado, en), d.ram.fracao,
                                      T("de ", "of ") + dados_pc.gb(d.ram.total, en) + " · "
                                      + dados_pc.gb(livre_ram, en) + T(" livres", " free"))
        livre_d = (d.disco.total - d.disco.usado) if d.disco.total and d.disco.usado is not None else None
        self.medidores["disco"].mostrar(T("Disco ", "Disk ") + d.disco_letra, dados_pc.gb(d.disco.usado, en),
                                        d.disco.fracao, T("de ", "of ") + dados_pc.gb(d.disco.total, en) + " · "
                                        + dados_pc.gb(livre_d, en) + T(" livres", " free"))

        q = e.get("quarentena")
        valores = {"sistema": (T("Sistema", "System"), d.sistema or nd),
                   "ligado": (T("Ligado há", "Up for"), dados_pc.duracao(d.ligado_ha_s, en)),
                   "rede": (T("Rede", "Network"), nd if d.rede is None else
                            T("Conectada", "Connected") if d.rede else T("Sem rede", "No network")),
                   "processos": (T("Processos rodando", "Running processes"),
                                 str(d.processos) if d.processos is not None else nd),
                   "quarentena": (T("Arquivos em quarentena", "Files in quarantine"), "—" if q is None else str(q))}
        for chave, (rot, val) in valores.items():
            self.linhas[chave][0].configure(text=rot)
            self.linhas[chave][1].configure(text=val)


class Medidor:
    """Cartão com nome, valor grande, barra e detalhe."""

    def __init__(self, app: App, pai) -> None:
        ctk = app.ctk
        self.quadro = ctk.CTkFrame(pai, fg_color=tema.CARTAO, corner_radius=16, border_width=1,
                                   border_color=tema.BORDA)
        topo = ctk.CTkFrame(self.quadro, fg_color="transparent")
        topo.pack(fill="x", padx=20, pady=(14, 0))
        self.nome = ctk.CTkLabel(topo, text="", font=app.f["normal"], text_color=tema.TEXTO_FRACO, anchor="w")
        self.nome.pack(side="left")
        self.valor = ctk.CTkLabel(topo, text="—", font=app.f["grande"], text_color=tema.TEXTO, anchor="e")
        self.valor.pack(side="right")
        self.barra = ctk.CTkProgressBar(self.quadro, height=8, corner_radius=6, fg_color=tema.BORDA,
                                        progress_color=tema.AZUL)
        self.barra.set(0)
        self.barra.pack(fill="x", padx=20, pady=(8, 0))
        self.detalhe = ctk.CTkLabel(self.quadro, text="", font=app.f["pequeno"], text_color=tema.TEXTO_APAGADO,
                                    anchor="w")
        self.detalhe.pack(fill="x", padx=20, pady=(4, 12))

    def mostrar(self, nome: str, valor: str, fracao: float | None, detalhe: str) -> None:
        self.nome.configure(text=nome)
        self.valor.configure(text=valor)
        f = fracao or 0.0
        cor = tema.VERMELHO if f >= 0.95 else tema.AMARELO if f >= 0.85 else tema.AZUL
        self.barra.configure(progress_color=cor)
        self.barra.set(f)
        self.detalhe.configure(text=detalhe)
