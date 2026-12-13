"""
O aplicativo do Nomad (versão 8.0): janela com barra lateral, nas cores da logo.

Feito com CustomTkinter (vai junto em nomad/_libs). Como a janela de chat
(janela.py), o aplicativo é só uma INTERFACE: o núcleo do Nomad roda numa
tarefa separada (ponte.py), e todo pedido de ação passa pelo porteiro como
sempre. Os botões das abas só digitam comandos / por você, na aba Conversa.

Abas:
- Início: dados do PC (uso de processador, vídeo, RAM e disco, sistema, há
  quanto tempo está ligado, rede, processos), lidos por dados_pc.py, só leitura.
- Conversa: a conversa com o Nomad (a mesma janela de chat, aqui dentro).
- Verificar, Quarentena, Histórico: por enquanto abrem a conversa com o comando
  certo; as telas próprias chegam com as próximas etapas.
- Ajustes: edição, idioma, jeito de explicar, sons e manutenção (comandos /).

Enquanto o Nomad abre (aviso, menu de edição), a aba Conversa fica à mostra.
Quando ele fica pronto, o aplicativo vai para o Início. Sempre que o Nomad
pedir uma resposta, ele volta para a Conversa e a aba fica amarela.

Se o CustomTkinter faltar ou der erro, o inicio.py abre a janela de chat antiga.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import NOME, VERSAO, dados_pc, janela as _janela, ponte, tema
from .idioma import T, ingles

RECURSOS = Path(__file__).resolve().parent / "recursos"
INTERVALO_DADOS_S = 2.0           # dados do PC: de 2 em 2 segundos
INTERVALO_TELA_MS = 400           # a tela confere o estado do Nomad
ABAS = ("inicio", "conversa", "verificar", "quarentena", "historico", "ajustes")


def abrir(fluxo: Callable, ctk=None) -> int | None:
    """Abre o aplicativo e roda o Nomad nele. None = não deu para abrir (o inicio.py tenta a janela antiga)."""
    try:
        if ctk is None:
            import customtkinter as ctk
        ctk.set_appearance_mode("dark")
        raiz = ctk.CTk()
    except Exception:  # noqa: BLE001 — sem CustomTkinter ou sem tela
        return None
    return _janela.rodar(raiz, lambda p: App(raiz, p, ctk), fluxo)


def _fonte(ctk, tamanho: int, negrito: bool = False):
    familia = "Segoe UI"
    try:
        import tkinter.font as tkfont
        if familia not in tkfont.families():
            familia = None
    except Exception:  # noqa: BLE001
        familia = None
    return ctk.CTkFont(family=familia, size=tamanho, weight="bold" if negrito else "normal") if familia \
        else ctk.CTkFont(size=tamanho, weight="bold" if negrito else "normal")


class App:
    def __init__(self, raiz, p: ponte.Ponte, ctk) -> None:
        import tkinter as tk
        self.tk, self.ctk, self.raiz, self.p = tk, ctk, raiz, p
        self.aba_atual: str | None = None
        self._pronto = False                      # o Nomad já chegou à conversa normal (pergunta "chat")
        self._fechando = False
        self._dados: dados_pc.DadosPC | None = None
        self._parar_coleta = threading.Event()

        raiz.title(f"{NOME} {VERSAO}")
        raiz.geometry("1200x760")
        raiz.minsize(980, 620)
        raiz.configure(fg_color=tema.FUNDO)
        self._icone()

        self.f = {"titulo": _fonte(ctk, 26, True), "grande": _fonte(ctk, 24, True), "normal": _fonte(ctk, 14),
                  "medio": _fonte(ctk, 15, True), "pequeno": _fonte(ctk, 12), "marca": _fonte(ctk, 20, True),
                  "nav": _fonte(ctk, 15)}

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

        self.cartao_versao = ctk.CTkFrame(lateral, fg_color=tema.CARTAO, corner_radius=10)
        self.cartao_versao.pack(side="bottom", fill="x", padx=14, pady=16)
        self.lbl_versao = ctk.CTkLabel(self.cartao_versao, text="", font=self.f["medio"], text_color=tema.TEXTO,
                                       anchor="w")
        self.lbl_versao.pack(fill="x", padx=12, pady=(10, 0))
        self.lbl_oficial = ctk.CTkLabel(self.cartao_versao, text="", font=self.f["pequeno"], anchor="w")
        self.lbl_oficial.pack(fill="x", padx=12)
        self.lbl_edicao = ctk.CTkLabel(self.cartao_versao, text="", font=self.f["pequeno"], anchor="w")
        self.lbl_edicao.pack(fill="x", padx=12, pady=(0, 10))

        # --- páginas ---------------------------------------------------------
        self.conteudo = ctk.CTkFrame(raiz, fg_color=tema.FUNDO, corner_radius=0)
        self.conteudo.pack(side="left", fill="both", expand=True)
        self.paginas: dict[str, object] = {}

        # Conversa: a janela de chat de sempre, montada dentro da aba
        quadro_chat = tk.Frame(self.conteudo, bg=_janela.FUNDO)
        self.chat = _janela.Janela(raiz, p, comandos=True, pai=quadro_chat, topo=False)
        self.paginas["conversa"] = quadro_chat
        raiz.protocol("WM_DELETE_WINDOW", self.ao_fechar)

        self.inicio = PaginaInicio(self)
        self.paginas["inicio"] = self.inicio.quadro
        self._construir_paginas_fixas()

        self.atualizar_textos()
        self.mostrar("conversa")
        raiz.after(INTERVALO_TELA_MS, self._ciclo)
        threading.Thread(target=self._coletar, name="nomad-dados-pc", daemon=True).start()

    def _construir_paginas_fixas(self) -> None:
        """Verificar, Quarentena, Histórico e Ajustes (refeitas quando o idioma muda)."""
        for chave in ("verificar", "quarentena", "historico", "ajustes"):
            antigo = self.paginas.pop(chave, None)
            if antigo is not None:
                antigo.destroy()
        self.paginas["verificar"] = self._pagina_atalhos(
            T("Verificar", "Scan"),
            T("A verificação completa do PC (Windows Defender, ClamAV e regras YARA) chega numa próxima versão. "
              "Por enquanto, peça na conversa: por exemplo, \"veja se há mineradoras\".",
              "The full PC scan (Windows Defender, ClamAV and YARA rules) comes in a later version. For now, ask in "
              "the conversation: for example, \"check for crypto miners\"."),
            [(T("Abrir a conversa", "Open the conversation"), None)])
        self.paginas["quarentena"] = self._pagina_atalhos(
            T("Quarentena", "Quarantine"),
            T("Arquivos isolados pelo Nomad. A tela própria chega numa próxima versão; por enquanto a lista abre "
              "na conversa, com um botão para cada arquivo.",
              "Files isolated by Nomad. Its own screen comes in a later version; for now the list opens in the "
              "conversation, with a button for each file."),
            [(T("Ver a quarentena", "View quarantine"), "/quarentena")])
        self.paginas["historico"] = self._pagina_atalhos(
            T("Histórico", "History"),
            T("Tudo o que o Nomad fez neste PC, com a opção de desfazer. A tela própria chega numa próxima "
              "versão; por enquanto o histórico abre na conversa.",
              "Everything Nomad did on this PC, with the option to undo. Its own screen comes in a later version; "
              "for now the history opens in the conversation."),
            [(T("Ver o histórico", "View history"), "/historico"),
             (T("Desfazer a última ação", "Undo the last action"), "/desfazer")])
        self.paginas["ajustes"] = self._pagina_ajustes()

    # -------------------------------------------------------------- base --
    def _icone(self) -> None:
        self._logo = None
        try:
            self._logo = self.tk.PhotoImage(master=self.raiz, file=str(RECURSOS / "logo_36.png"))
        except Exception:  # noqa: BLE001 — sem a imagem, só o nome NOMAD
            pass
        try:
            import os
            if os.name == "nt":
                self.raiz.iconbitmap(str(RECURSOS / "nomad.ico"))
            else:
                self._icone_grande = self.tk.PhotoImage(master=self.raiz, file=str(RECURSOS / "logo_256.png"))
                self.raiz.iconphoto(True, self._icone_grande)
        except Exception:  # noqa: BLE001
            pass

    def mostrar(self, aba: str) -> None:
        if aba == self.aba_atual:
            return
        for quadro in self.paginas.values():
            quadro.pack_forget()
        self.paginas[aba].pack(fill="both", expand=True)
        self.aba_atual = aba
        self._pintar_nav()
        if aba == "conversa":
            try:
                self.chat.entrada.focus_set()
            except Exception:  # noqa: BLE001
                pass

    def _pintar_nav(self) -> None:
        esperando = self._espera_voce()
        for chave, b in self.nav.items():
            ativo = chave == self.aba_atual
            cor_texto = "#ffffff" if ativo else tema.TEXTO_FRACO
            if chave == "conversa" and esperando and not ativo:
                cor_texto = tema.AMARELO
            b.configure(fg_color=tema.AZUL_ESCURO if ativo else "transparent", text_color=cor_texto)

    def _espera_voce(self) -> bool:
        pergunta = self.chat.pergunta
        return pergunta is not None and pergunta.espera_voce

    def comando(self, texto: str | None) -> None:
        """Botões das abas: vão para a Conversa e digitam o comando (se o Nomad estiver pronto para ele)."""
        self.mostrar("conversa")
        if texto is None:
            return
        pergunta = self.chat.pergunta
        if pergunta is None or pergunta.tipo != "chat" or self.p.ocupado:
            self.chat._aviso(T("Termine o que o Nomad está fazendo e tente de novo.",
                               "Finish what Nomad is doing and try again."))
            return
        self.chat.enviar(texto)

    def ao_fechar(self) -> None:
        self.chat.ao_fechar()                     # pergunta antes se houver uma tarefa rodando
        if self.chat._fechando:
            self._parar_coleta.set()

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
            elif pergunta is not None and pergunta.espera_voce and self.aba_atual != "conversa" \
                    and pergunta.tipo != "chat":
                self.mostrar("conversa")           # o Nomad precisa de uma resposta
            self._pintar_nav()
            self.atualizar_textos()
            if self.aba_atual == "inicio" and self._dados is not None:
                self.inicio.atualizar(self._dados, self.p.estado())
        except self.tk.TclError:
            return
        self.raiz.after(INTERVALO_TELA_MS, self._ciclo)

    def _coletar(self) -> None:
        """Tarefa separada: lê os dados do PC sem nunca mexer na janela (o Tk só é usado na tarefa principal)."""
        try:
            e = self.p.estado()
            coletor = dados_pc.Coletor(gpu_nome=e.get("gpu_nome"), vram_gb=e.get("vram_gb"))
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
            atual = self.aba_atual
            self._construir_paginas_fixas()
            if atual in ("verificar", "quarentena", "historico", "ajustes"):
                self.aba_atual = None
                self.mostrar(atual)
        self._idioma_paginas = e["idioma"]

    # ----------------------------------------------------------- páginas --
    def _titulo(self, pai, titulo: str, subtitulo: str = ""):
        ctk = self.ctk
        cab = ctk.CTkFrame(pai, fg_color="transparent")
        cab.pack(fill="x", padx=40, pady=(32, 16))
        ctk.CTkLabel(cab, text=titulo, font=self.f["titulo"], text_color=tema.TEXTO, anchor="w").pack(fill="x")
        if subtitulo:
            ctk.CTkLabel(cab, text=subtitulo, font=self.f["normal"], text_color=tema.TEXTO_FRACO, anchor="w",
                         justify="left", wraplength=820).pack(fill="x", pady=(4, 0))
        return cab

    def botao(self, pai, texto: str, comando, principal: bool = False):
        ctk = self.ctk
        if principal:
            return ctk.CTkButton(pai, text=texto, command=comando, height=44, corner_radius=12, font=self.f["medio"],
                                 fg_color=tema.AZUL, hover_color="#7A9DFF", text_color=tema.TEXTO_SOBRE_AZUL)
        return ctk.CTkButton(pai, text=texto, command=comando, height=44, corner_radius=12, font=self.f["normal"],
                             fg_color=tema.BOTAO, hover_color=tema.BORDA, border_width=1,
                             border_color=tema.BOTAO_BORDA, text_color=tema.TEXTO)

    def _pagina_atalhos(self, titulo: str, texto: str, botoes: list[tuple[str, str | None]]):
        quadro = self.ctk.CTkFrame(self.conteudo, fg_color=tema.FUNDO, corner_radius=0)
        self._titulo(quadro, titulo, texto)
        linha = self.ctk.CTkFrame(quadro, fg_color="transparent")
        linha.pack(fill="x", padx=40)
        for i, (rotulo, comando) in enumerate(botoes):
            self.botao(linha, rotulo, lambda c=comando: self.comando(c), principal=i == 0).pack(
                side="left", padx=(0, 10))
        return quadro

    def _pagina_ajustes(self):
        ctk = self.ctk
        quadro = ctk.CTkFrame(self.conteudo, fg_color=tema.FUNDO, corner_radius=0)
        self._titulo(quadro, T("Ajustes", "Settings"),
                     T("Cada botão faz o pedido na Conversa, onde o Nomad confirma com você.",
                       "Each button makes the request in the Chat, where Nomad confirms it with you."))
        corpo = ctk.CTkFrame(quadro, fg_color="transparent")
        corpo.pack(fill="both", expand=True, padx=40)
        edicoes = ctk.CTkFrame(corpo, fg_color=tema.LATERAL, corner_radius=12, border_width=1,
                               border_color=tema.BORDA_FRACA)
        edicoes.pack(fill="x", pady=(0, 16))
        for cor, nome, pt, en in ((tema.AZUL, "Nomad", "IA completa e mais inteligente. Para PCs bons (6 GB de "
                                   "vídeo ou 16 GB de RAM).", "Full, smarter AI. For good PCs (6 GB of video "
                                   "memory or 16 GB of RAM)."),
                                  (tema.VERDE, "nomad-L", "IA mais leve e rápida. Para PCs mais simples (8 GB de "
                                   "RAM).", "Lighter, faster AI. For simpler PCs (8 GB of RAM)."),
                                  (tema.VERMELHO, "nomad-0", "Sem IA. Modo de emergência: verificações e correções "
                                   "por botões.", "No AI. Emergency mode: checks and fixes with buttons.")):
            linha = ctk.CTkFrame(edicoes, fg_color="transparent")
            linha.pack(fill="x", padx=14, pady=4)
            ctk.CTkLabel(linha, text=nome, width=80, anchor="w", font=self.f["medio"], text_color=cor).pack(
                side="left")
            ctk.CTkLabel(linha, text=T(pt, en), anchor="w", font=self.f["normal"], text_color=tema.TEXTO).pack(
                side="left", fill="x")
        grade = ctk.CTkFrame(corpo, fg_color="transparent")
        grade.pack(fill="x")
        botoes = ((T("Trocar a edição", "Change edition"), "/versao"),
                  (T("Idioma: Português / English", "Language: Português / English"), "idioma"),
                  (T("Jeito de explicar: leigo / técnico", "Explanations: simple / technical"), "modo"),
                  (T("Sons de aviso (liga/desliga)", "Alert sounds (on/off)"), "/som"),
                  (T("Atualizar o Nomad", "Update Nomad"), "/atualizar"),
                  (T("Baixar a IA", "Download the AI"), "/baixar"),
                  (T("Modelos de IA", "AI models"), "/modelo"),
                  (T("Registros deste PC", "This PC's logs"), "/logs"),
                  (T("Status completo", "Full status"), "/status"),
                  (T("Ajuda", "Help"), "/ajuda"))
        for i, (rotulo, comando) in enumerate(botoes):
            b = self.botao(grade, rotulo, lambda c=comando: self._ajuste(c), principal=comando == "/atualizar")
            b.grid(row=i // 2, column=i % 2, sticky="ew", padx=(0, 10), pady=5)
        grade.grid_columnconfigure((0, 1), weight=1, uniform="a")
        ctk.CTkLabel(corpo, text="Created by: brunovrl08", font=self.f["pequeno"], text_color=tema.TEXTO_APAGADO,
                     anchor="w").pack(fill="x", pady=(14, 0))
        return quadro

    def _ajuste(self, comando: str) -> None:
        e = self.p.estado()
        if comando == "idioma":
            comando = "/idioma " + ("pt" if e.get("idioma") == "en" else "en")
        elif comando == "modo":
            comando = "/modo " + ("leigo" if e.get("modo") == "tecnico" else "tecnico")
        self.comando(comando)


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
        self.btn_conversa = app.botao(self.faixa, "", lambda: app.mostrar("conversa"), principal=True)
        self.btn_conversa.pack(side="right", padx=24)

        grade = ctk.CTkFrame(corpo, fg_color="transparent")
        grade.pack(fill="x")
        grade.grid_columnconfigure((0, 1), weight=1, uniform="m")
        self.medidores = {}
        for i, chave in enumerate(("cpu", "gpu", "ram", "disco")):
            m = Medidor(app, grade)
            m.quadro.grid(row=i // 2, column=i % 2, sticky="ew", padx=(0 if i % 2 == 0 else 8, 8 if i % 2 == 0 else 0),
                          pady=8)
            self.medidores[chave] = m

        self.lista = ctk.CTkFrame(corpo, fg_color=tema.LATERAL, corner_radius=16, border_width=1,
                                  border_color=tema.BORDA_FRACA)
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
            text=T("A verificação completa do PC chega numa próxima versão. Peça na conversa o que precisar.",
                   "The full PC scan comes in a later version. Ask in the chat for what you need."),
            text_color=tema.TEXTO_FRACO)
        self.btn_conversa.configure(text=T("Abrir a conversa", "Open the chat"))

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
