"""
Interface de chat do Nomad no terminal.

- Abre com o banner da edição escolhida no menu (Nomad, nomad-L ou nomad-0)
  e, se houver problemas, avisos curtos abaixo dele.
- Prompt "nomad> ", "nomad-L> " ou "nomad-0> ", cada um na cor da edição
  (vermelho no Modo de Emergência).
- Linhas que começam com "/" são COMANDOS INTERNOS, tratados aqui em código.
  Eles só podem ser acionados pelo usuário, nunca pelo LLM.
- Nenhum comando cria uma versão oficial (isso só o GitHub do autor faz).
  O nomad-D e os comandos de desenvolvedor foram retirados na versão 7.9.
- O resto é conversa com a IA (cerebro.py). O motor carrega em segundo plano
  enquanto o banner aparece; se o usuário escrever antes, o chat espera.
- Interface em português ou inglês (/idioma).

Cores: ameaças e bloqueios em vermelho, suspeitos e confirmações em amarelo,
sucesso em verde.
"""
from __future__ import annotations

import difflib
import os
import re
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import (aparencia, atualizador, baixador, banner, desempenho, edicoes, idioma, integridade, ponte, preferencias,
               primeira_abertura, sons, terminal, versoes)
from .catalogo import Nivel
from .cerebro import Cerebro
from .ferramentas import ErroFerramenta, contexto_padrao, criar_executores
from .ferramentas.arquivos import Resultado
from .historico import Historico, inverso
from .registro import Registro
from .idioma import T, sim
from .motor import MINIMO_TOKENS_POR_SEGUNDO, PERFIL_MOTOR, Motor
from .sessao import Linha, Sessao
TAMANHO_MAXIMO_ENTRADA = 4000
SAIR = object()


@dataclass(frozen=True)
class Comando:
    nome: str
    pt: str
    en: str
    etapa: int | None = None       # None = já disponível
    uso: str = ""
    apelido_de: str | None = None  # ex.: /language → /idioma

    @property
    def descricao(self) -> str:
        return T(self.pt, self.en)

    def existe(self, raiz: Path) -> bool:
        return True


COMANDOS: tuple[Comando, ...] = (
    Comando("/ajuda", "mostra esta lista", "shows this list"),
    Comando("/status", "integridade, este PC, edição e modelo", "integrity, this PC, edition and model",
            uso="/status [completo]"),
    Comando("/versao", "abre o menu para trocar de edição", "opens the menu to switch edition"),
    Comando("/idioma", "muda o idioma: português ou inglês", "changes the language: Portuguese or English",
            uso="/idioma pt|en"),
    Comando("/som", "liga ou desliga os sons de aviso do Windows", "turns the Windows alert sounds on or off",
            uso="/som [ligar|desligar]"),
    Comando("/modelo", "modelos disponíveis e qual está em uso", "available models and which one is in use"),
    Comando("/modo", "jeito de explicar: leigo (simples) ou técnico", "explanation style: simple or technical",
            uso="/modo leigo|tecnico"),
    Comando("/pensamento", "mostra ou esconde o raciocínio da IA", "shows or hides the AI reasoning",
            uso="/pensamento [mostrar|esconder]"),
    Comando("/nova", "começa uma conversa nova (a IA esquece a anterior)",
            "starts a new conversation (the AI forgets the previous one)"),
    Comando("/baixar", "baixa o motor e o modelo de IA desta edição", "downloads this edition's AI engine and model"),
    Comando("/atualizar", "atualiza, repara ou volta a versão do Nomad (mesmo que o Atualizar Nomad)",
            "updates, repairs or rolls back Nomad (same as Update Nomad)", uso="/atualizar [link do GitHub ou arquivo]"),
    Comando("/quarentena", "lista, restaura ou apaga arquivos isolados", "lists, restores or deletes isolated files",
            uso="/quarentena [restaurar <id> | apagar <id>]"),
    Comando("/procurar", "procura mineradoras, sinais de ransomware ou processos pesados",
            "looks for crypto miners, ransomware signs or heavy processes",
            uso="/procurar mineradoras|ransomware|processos"),
    Comando("/fundo", "fundo translúcido do aplicativo (Windows 11)", "translucent app background (Windows 11)",
            uso="/fundo ligado|desligado"),
    Comando("/simular", "liga ou desliga o modo simulação (mostra sem executar)",
            "turns simulation mode on or off (shows without running)"),
    Comando("/desfazer", "desfaz a última ação", "undoes the last action"),
    Comando("/historico", "ações feitas e o que dá para desfazer", "actions taken and what can be undone",
            uso="/historico [desfazer <id> | pedido <id>]"),
    Comando("/limpar", "limpa a tela", "clears the screen"),
    Comando("/sair", "fecha o Nomad", "closes Nomad"),
    Comando("/logs", "exporta ou apaga os registros deste PC", "exports or deletes this PC's logs"),
    # --- próximas etapas ---

    Comando("/diagnostico", "investiga problemas (internet, som, lentidão...)",
            "investigates problems (internet, sound, slowness...)", 7),
    Comando("/atualizar_foto", "atualiza a foto do sistema", "updates the system snapshot", 8),
    Comando("/verificacao_rapida", "varredura rápida do PC", "quick PC scan", 10),
    Comando("/verificacao_completa", "varredura completa do PC", "full PC scan", 10),
    Comando("/atualizar_assinaturas", "baixa assinaturas novas do ClamAV e YARA",
            "downloads new ClamAV and YARA signatures", 10),
    Comando("/relatorio", "gera o relatório HTML", "generates the HTML report", 12),
    Comando("/vigia", "monitoramento em segundo plano", "background monitoring", 12),
    Comando("/language", "", "", apelido_de="/idioma"),
    Comando("/help", "", "", apelido_de="/ajuda"),
    Comando("/exit", "", "", apelido_de="/sair"),
)
POR_NOME = {c.nome: c for c in COMANDOS}


def _sem_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


def limpar_entrada(texto: str) -> tuple[str, bool]:
    """Remove caracteres de controle e limita o tamanho. Devolve (texto, foi_cortado)."""
    limpo = "".join(" " if c == "\t" else c for c in texto if c == "\t" or c.isprintable())
    limpo = limpo.strip()
    cortado = len(limpo) > TAMANHO_MAXIMO_ENTRADA
    return limpo[:TAMANHO_MAXIMO_ENTRADA], cortado


class Chat:
    def __init__(self, sessao: Sessao, perguntar: Callable[[str], str] = input,
                 mostrar: Callable[[str], None] = print, limpar_tela: bool = True,
                 fabrica_motor: Callable[[versoes.Escolha], object] | None = None, janela=None) -> None:
        self.s = sessao
        self._ler = perguntar              # leitura crua do teclado (o prompt principal usa esta)
        self.janela = janela               # ponte.Ponte quando o Nomad roda na janela gráfica
        self._ler_chat = janela.perguntar_chat if janela is not None else perguntar
        if janela is not None:
            janela.fonte_estado = self.estado_para_janela
        self._esperando = 0.0              # segundos parados esperando o usuário (não contam como trabalho)
        self.mostrar = mostrar
        self.limpar_tela = limpar_tela
        self._fabrica_motor = fabrica_motor or self._motor_padrao
        self._bruto = ""
        e = sessao.escolha
        self.registro = Registro(sessao.pc.pasta / "logs")
        self.historico_acoes = Historico(sessao.pc.pasta / "historico.jsonl")
        self.ctx = contexto_padrao(sessao.raiz, sessao.pc.pasta, sessao.pc.id, sessao.pc.nome, self._verificar_destino,
                                   sessao.pastas)
        self.cerebro = Cerebro(sessao.porteiro, e.versao, e.modelo_geral.contexto if e.modelo_geral else 8192,
                               lambda: self.s.modo, sessao.pastas, sessao.admin, executores=criar_executores(self.ctx),
                               raiz_nomad=str(sessao.raiz), registro=self.registro,
                               historico_acoes=self.historico_acoes)
        self.cerebro.quarentena = self.ctx.quarentena      # nomes citados → ids da quarentena (localizar.py)

    def perguntar(self, rotulo: str) -> str:
        """Toda pergunta ao usuário (confirmação, escolha, "sim") toca o som de atenção do Windows."""
        sons.tocar("pergunta")
        inicio = time.monotonic()
        try:
            return self._ler(rotulo)
        finally:
            self._esperando += time.monotonic() - inicio

    def _tarefa(self, funcao, *args):
        """Roda um comando ou uma conversa; se levou tempo (sem contar a espera pelo usuário), toca o som de fim."""
        inicio, esperando_antes = time.monotonic(), self._esperando
        try:
            return funcao(*args)
        finally:
            trabalho = time.monotonic() - inicio - (self._esperando - esperando_antes)
            if trabalho >= sons.DURACAO_MINIMA_FIM:
                sons.tocar("fim")

    # ------------------------------------------------------------ saída --
    def escrever(self, texto: str = "", cor: str | None = None) -> None:
        self.mostrar(terminal.cor(texto, cor) if cor else texto)

    def escrever_parcial(self, texto: str) -> None:
        """A linha que a IA ainda está escrevendo ("" apaga). Só num console com cores ou na janela."""
        if not (sys.stdout and sys.stdout.isatty() and terminal.ansi_ativo()):
            return
        if self.janela is None:
            import shutil
            visivel = re.sub(r"\x1b\[[0-9;]*m", "", texto)
            if len(visivel) >= shutil.get_terminal_size((80, 24)).columns - 1:
                return                    # linha longa demais para redesenhar no terminal: aparece quando terminar
        sys.stdout.write("\r\x1b[2K" + texto)
        sys.stdout.flush()

    def escrever_linhas(self, linhas: list[Linha]) -> None:
        for texto, cor in linhas:
            self.escrever(texto, cor)

    @property
    def prompt(self) -> str:
        ed = self.s.edicao_exibida
        texto = ed.prompt.replace("> ", T(" [SIMULAÇÃO]> ", " [SIMULATION]> ")) if self.cerebro.simulacao else ed.prompt
        return terminal.cor(texto, "vermelho" if self.s.emergencia else ed.cor)

    def abrir(self, com_avisos: bool = True) -> None:
        banner.mostrar(self.s.edicao_exibida.codigo, self.s.emergencia, self.mostrar, limpar=self.limpar_tela)
        self.escrever(self.linha_da_versao(), "verde" if self.s.assinatura == "oficial" else "vermelho")
        if com_avisos:
            avisos = self.s.avisos_de_abertura()
            if avisos:
                self.escrever()
                self.escrever_linhas(avisos)
        self.escrever()

    def estado_para_janela(self) -> dict:
        """Barra de cima da janela: edição, OFICIAL ou não, idioma e versão. Nunca o nome do modelo."""
        from . import NOME, VERSAO
        ed = self.s.edicao_exibida
        motor = self.s.motor
        if self.s.emergencia or motor is None:
            ia = "sem_ia"
        else:
            ia = motor.estado.situacao               # carregando | pronto | falhou | parado
        estado = {"nome": NOME, "versao": VERSAO, "edicao": ed.nome,
                  "cor": "vermelho" if self.s.emergencia else ed.cor,
                  "oficial": self.s.assinatura == "oficial", "idioma": "en" if idioma.ingles() else "pt",
                  "modo": self.s.modo, "ia": ia}
        # Para a tela Início do aplicativo (8.0): só leitura, nada aqui muda o PC.
        hw = self.s.compat.hardware
        estado.update({"gpu_nome": hw.gpu_nome, "vram_gb": hw.vram_gb, "ram_total_gb": hw.ram_total_gb,
                       "impressao": self.s.manifesto.impressao_digital, "quarentena": None,
                       "som": sons.ligado(), "fundo": aparencia.ler_preferencia(self.s.raiz),
                       # As abas Quarentena e Histórico só LEEM estes arquivos; mudanças passam pelos comandos.
                       "pasta_quarentena": str(self.ctx.quarentena.pasta), "pc_id": self.s.pc.id,
                       "arquivo_historico": str(self.historico_acoes.arquivo)})
        try:
            estado["quarentena"] = sum(1 for i in self.ctx.quarentena.itens() if i.get("estado") == "isolado")
        except Exception:  # noqa: BLE001 — sem quarentena ainda (ou índice ilegível): a tela mostra "—"
            pass
        return estado

    def linha_da_versao(self) -> str:
        """Ex.: "Nomad 7.6 · OFICIAL". Quem decide "oficial" é a assinatura, nunca o nome."""
        from . import NOME, VERSAO
        oficial = self.s.assinatura == "oficial"
        return f"{NOME} {VERSAO} · " + (T("OFICIAL", "OFFICIAL") if oficial else T("NÃO OFICIAL", "UNOFFICIAL"))

    # ------------------------------------------------------------- laço --
    def executar(self) -> int:
        self.abrir()
        self._iniciar_motor()
        try:
            return self._laco()
        finally:
            if self.s.motor is not None:
                self.s.motor.parar()

    def _laco(self) -> int:
        ctrl_c_seguidos = 0
        while True:
            try:
                bruto = self._ler_chat(self.prompt)
                ctrl_c_seguidos = 0
            except EOFError:
                break
            except KeyboardInterrupt:
                if self.janela is not None:          # um "Parar" que chegou depois do fim da tarefa
                    continue
                ctrl_c_seguidos += 1
                if ctrl_c_seguidos >= 2:
                    break
                self.escrever()
                self.escrever(T("(para sair, digite /sair ou aperte Ctrl+C de novo)",
                                "(to quit, type /sair or press Ctrl+C again)"), "cinza")
                continue
            texto, cortado = limpar_entrada(bruto)
            if not texto:
                continue
            if cortado:
                self.escrever(T(f"(sua mensagem foi cortada em {TAMANHO_MAXIMO_ENTRADA} caracteres)",
                                f"(your message was cut at {TAMANHO_MAXIMO_ENTRADA} characters)"), "amarelo")
            try:
                if texto.startswith("/"):
                    if self._tarefa(self.comando, texto) is SAIR:
                        if self.janela is not None:
                            self.janela.fechar_ao_terminar = True
                        break
                else:
                    self._tarefa(self.conversar, texto)
            except KeyboardInterrupt:                  # Ctrl+C ou botão Parar: para só esta tarefa
                self.escrever()
                self.escrever(T("Interrompido.", "Interrupted."), "amarelo")
        self.escrever()
        self.escrever(T("Até mais!", "See you!"), "ciano")
        return 0

    # ------------------------------------------------------------ motor --
    def _motor_padrao(self, e: versoes.Escolha) -> Motor:
        s = self.s
        return Motor(s.raiz, e.motor, e.modelo_geral.arquivo, e.modelo_geral.contexto, e.recomendacao.motor_tipo,
                     s.pc.pasta / "logs",
                     verificar_executavel=lambda rel: integridade.verificar_arquivo(s.raiz, s.manifesto, rel))

    def _iniciar_motor(self) -> None:
        e = self.s.escolha
        if self.s.motor is not None:
            self.s.motor.parar()
            self.s.motor = None
        self.cerebro.versao = e.versao
        if e.versao == "emergencia" or e.modelo_geral is None or e.motor is None:
            return
        self.cerebro.contexto_tokens = e.modelo_geral.contexto
        self.s.motor = self._fabrica_motor(e)
        self.s.motor.iniciar()

    def _nome_ia(self, versao: str) -> str:
        return {"normal": "Normal", "lite": "Lite", "emergencia": T("EMERGÊNCIA (sem IA)", "EMERGENCY (no AI)")}[versao]

    def _depois_de_trocar(self, anterior) -> None:
        """Mostra a situação nova e religa a IA se o modelo mudou."""
        e = self.s.escolha
        ed = self.s.edicao_exibida
        cor = "vermelho" if e.versao == "emergencia" else ed.cor
        self.escrever(T("Agora: ", "Now: ") + f"{ed.nome} · " + T("IA ", "AI ") + self._nome_ia(e.versao), cor)
        for a in e.avisos:
            self.escrever(f"⚠ {a}", "amarelo")
        if (e.versao, e.modelo_geral) != anterior:
            self.cerebro.nova_conversa()
            self._iniciar_motor()
            if self.s.motor is not None:
                self.escrever(T("Carregando a IA em segundo plano...", "Loading the AI in the background..."), "cinza")

    def _descer(self) -> None:
        """A IA falhou ou ficou lenta: Nomad → nomad-L → nomad-0."""
        anterior = (self.s.escolha.versao, self.s.escolha.modelo_geral)
        abaixo = versoes.versao_abaixo(self.s.escolha.versao)
        self.s.definir_edicao("l" if abaixo == "lite" else "0")
        self._depois_de_trocar(anterior)

    def _oferecer_descer(self, motivo: str) -> None:
        self.escrever(motivo, "vermelho")
        abaixo = versoes.versao_abaixo(self.s.escolha.versao)
        if abaixo is None:
            return
        destino = "nomad-L" if abaixo == "lite" else T("o nomad-0 (sem IA)", "nomad-0 (no AI)")
        resposta = self.perguntar(T(f"Quer passar para {destino}? [S/N] ", f"Switch to {destino}? [Y/N] "))
        if sim(resposta):
            self._descer()

    @contextmanager
    def aguardar(self, rotulo: str):
        """Indicador "pensando... 3 s" enquanto espera (só num console de verdade)."""
        if not sys.stdout.isatty():
            yield
            return
        parar = threading.Event()
        inicio = time.monotonic()

        def girar() -> None:
            quadros, i = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏", 0
            while not parar.wait(0.15):
                segundos = int(time.monotonic() - inicio)
                sys.stdout.write("\r" + terminal.cor(f"{quadros[i % 10]} {rotulo}... {segundos} s", "cinza"))
                sys.stdout.flush()
                i += 1

        t = threading.Thread(target=girar, daemon=True)
        t.start()
        try:
            yield
        finally:
            parar.set()
            t.join()
            sys.stdout.write("\r\x1b[2K" if terminal.ansi_ativo() else "\r" + " " * 60 + "\r")
            sys.stdout.flush()

    def _ia_pronta(self) -> bool:
        motor = self.s.motor
        if motor is None:
            self._oferecer_descer(T("A IA não está disponível nesta versão.", "The AI is not available in this version."))
            return False
        if motor.estado.situacao == "carregando":
            try:
                with self.aguardar(T("carregando a IA", "loading the AI")):
                    while motor.esperar(0.2) == "carregando":
                        pass
            except KeyboardInterrupt:
                self.escrever(T("Espera interrompida. A IA continua carregando: pergunte de novo daqui a pouco.",
                                "Wait interrupted. The AI keeps loading: ask again in a moment."),
                              "amarelo")
                return False
        if motor.estado.situacao != "pronto":
            self._oferecer_descer(T(f"A IA não pôde ser carregada: {motor.estado.detalhe}.",
                                    f"The AI could not be loaded: {motor.estado.detalhe}."))
            return False
        self.cerebro.cliente = motor.cliente
        self._medir_se_preciso()
        return self.s.motor is motor and motor.estado.situacao == "pronto"

    def _medir_se_preciso(self) -> None:
        e, motor = self.s.escolha, self.s.motor
        medidas = self.s.desempenho.setdefault("tokens_por_segundo", {})
        if not isinstance(medidas, dict):
            medidas = self.s.desempenho["tokens_por_segundo"] = {}
        chave = f"{e.modelo_geral.nome} (perfil {PERFIL_MOTOR})" if e.modelo_geral else None
        if chave is None or chave in medidas:
            motor.estado.tokens_por_segundo = medidas.get(chave) if chave else None
            return
        with self.aguardar(T("medindo a velocidade da IA (só na primeira vez)",
                             "measuring the AI speed (first time only)")):
            tps = motor.medir_velocidade()
        if tps is None:
            return
        medidas[chave] = tps
        try:
            desempenho.salvar(self.s.pc.pasta, self.s.desempenho)
        except OSError:
            pass
        self.escrever(T(f"Velocidade da IA neste PC: {tps:.1f} tokens/s.", f"AI speed on this PC: {tps:.1f} tokens/s."),
                      "cinza")
        if tps < MINIMO_TOKENS_POR_SEGUNDO:
            self._oferecer_descer(T("A IA está lenta demais neste PC para conversar bem.",
                                    "The AI is too slow on this PC to chat well."))

    def conversar(self, texto: str) -> None:
        if self.s.emergencia:
            self.escrever(T("Modo de Emergência (sem IA): o menu de ferramentas chega na Etapa 12.",
                            "Emergency Mode (no AI): the tools menu arrives in Stage 12."), "cinza")
            return
        if not self._ia_pronta():
            return
        self.cerebro.responder(texto, self)

    # --------------------------------------------------------- comandos --
    def _visiveis(self) -> dict[str, Comando]:
        """Comandos que existem."""
        return dict(POR_NOME)

    def comando(self, texto: str):
        partes = texto.split()
        self._bruto = texto[len(partes[0]):].strip()      # argumentos como digitados (caminhos, links)
        nome = _sem_acentos(partes[0].lower())
        args = [_sem_acentos(a.lower()) for a in partes[1:]]
        visiveis = self._visiveis()
        cmd = visiveis.get(nome)
        if cmd is None:
            parecidos = difflib.get_close_matches(nome, visiveis.keys(), n=1, cutoff=0.6)
            dica = (T(f" Você quis dizer {parecidos[0]}?", f" Did you mean {parecidos[0]}?") if parecidos
                    else T(" Digite /ajuda para ver a lista.", " Type /ajuda to see the list."))
            self.escrever(T("Comando desconhecido: ", "Unknown command: ") + f"{partes[0]}.{dica}", "amarelo")
            return None
        if cmd.apelido_de:
            cmd = POR_NOME[cmd.apelido_de]
        if cmd.etapa is not None:
            self.escrever(T(f"{cmd.nome} chega na Etapa {cmd.etapa}.", f"{cmd.nome} arrives in Stage {cmd.etapa}."),
                          "cinza")
            return None
        metodo = getattr(self, "cmd_" + cmd.nome[1:])
        try:
            return metodo(args)
        except (EOFError, KeyboardInterrupt):
            self.escrever()
            self.escrever(T("Cancelado.", "Cancelled."), "amarelo")
            return None

    def cmd_sair(self, _args):
        return SAIR

    def cmd_limpar(self, _args):
        self.abrir(com_avisos=False)

    def cmd_ajuda(self, _args):
        self.escrever(T("COMANDOS", "COMMANDS"), "ciano")
        existentes = [c for c in COMANDOS if c.existe(self.s.raiz)]
        for c in existentes:
            if c.etapa is None and not c.apelido_de:
                self.escrever(f"  {(c.uso or c.nome):<44} {c.descricao}")
        self.escrever()
        self.escrever(T("Chegam nas próximas etapas:", "Coming in the next stages:"), "cinza")
        for c in existentes:
            if c.etapa is not None:
                self.escrever(f"  {c.nome:<44} {c.descricao} (" + T("Etapa", "Stage") + f" {c.etapa})", "cinza")
        self.escrever()
        self.escrever(T("Qualquer texto que não comece com / é uma mensagem para a IA.",
                        "Any text that does not start with / is a message to the AI."), "cinza")

    def cmd_status(self, args):
        if args and args[0] in ("completo", "full"):
            self.escrever(T("Conferindo todos os arquivos do Nomad byte a byte (inclusive os modelos)...",
                            "Checking every Nomad file byte by byte (including the models)..."))
            barra = terminal.BarraProgresso(T("Verificando", "Checking"))
            r = integridade.verificar(self.s.raiz, self.s.manifesto, modo="completo", progresso=barra)
            barra.fim()
            if not r.ok:
                self.escrever(T(f"⚠ {len(r.problemas)} problema(s) de integridade encontrados AGORA:",
                                f"⚠ {len(r.problemas)} integrity problem(s) found NOW:"), "vermelho")
                for linha in integridade.relatorio_problemas(r):
                    self.escrever(linha, "vermelho")
                self.escrever(T("Feche o Nomad (/sair) e não o use até entender o que mudou.",
                                "Close Nomad (/sair) and do not use it until you understand what changed."), "vermelho")
                return None
            self.s.integridade = r
            self.escrever(T("Tudo conferido: modo completo.", "Everything checked: full mode."), "verde")
        elif args:
            self.escrever(T("Uso: /status ou /status completo", "Usage: /status or /status completo"), "amarelo")
            return None
        self.escrever_linhas(self.s.linhas_status())

    # ---------------------------------------------------------- /versao --
    def cmd_versao(self, _args):
        """Abre o mesmo menu da abertura para trocar de edição."""
        e = self.s.escolha
        ed = self.s.edicao_exibida
        self.escrever(T("Em uso: ", "In use: ") + f"{ed.nome} · " + T("IA ", "AI ") + self._nome_ia(e.versao),
                      "vermelho" if self.s.emergencia else ed.cor)

        def alternar_idioma() -> None:
            novo = "pt" if idioma.ingles() else "en"
            idioma.definir(novo)
            try:
                preferencias.gravar(self.s.pc.pasta, "idioma", novo)
            except OSError:
                pass

        codigo = edicoes.menu(e.recomendacao.versao, " · ".join(e.recomendacao.motivos), self.perguntar,
                              self.escrever, alternar_idioma)
        if codigo is None or codigo == self.s.edicao_codigo:
            self.escrever(T("Nada foi alterado.", "Nothing was changed."), "cinza")
            return None
        anterior = (e.versao, e.modelo_geral)
        primeira_abertura.oferecer(self.s, codigo, self.perguntar, self.escrever)   # falta o modelo? oferece baixar
        self.s.definir_edicao(codigo)
        self._depois_de_trocar(anterior)
        self.abrir()

    # ---------------------------------------------------------- /baixar --
    def cmd_baixar(self, _args):
        """Baixa o motor e o modelo que faltam para a edição em uso (mesmo fluxo da primeira abertura)."""
        codigo = self.s.edicao_codigo
        if codigo == "0":
            self.escrever(T("O nomad-0 não usa IA. Para usar a IA, escolha o Nomad ou o nomad-L com /versao.",
                            "nomad-0 does not use AI. To use the AI, choose Nomad or nomad-L with /versao."))
            return None
        try:
            faltam = primeira_abertura.itens_necessarios(self.s, codigo)
        except baixador.ErroDownload as e:
            self.escrever(T(f"Não foi possível preparar os downloads: {e}.", f"Could not prepare the downloads: {e}."),
                          "vermelho")
            return None
        if not faltam:
            self.escrever(T("Nada a baixar: o motor e o modelo desta edição já estão aqui.",
                            "Nothing to download: this edition's engine and model are already here."), "verde")
            return None
        e = self.s.escolha
        anterior = (e.versao, e.modelo_geral)
        if primeira_abertura.oferecer(self.s, codigo, self.perguntar, self.escrever):
            self.s.reescolher_versao()
            self._depois_de_trocar(anterior)
        return None

    # ---------------------------------------------------------- /idioma --
    def cmd_idioma(self, args):
        escolha = {"pt": "pt", "portugues": "pt", "portuguese": "pt", "br": "pt",
                   "en": "en", "ingles": "en", "english": "en"}.get(args[0] if args else "")
        if escolha is None:
            self.escrever(T("Idioma atual: Português. Use /idioma pt ou /idioma en.",
                            "Current language: English. Use /idioma pt or /idioma en."))
            return None
        idioma.definir(escolha)
        try:
            preferencias.gravar(self.s.pc.pasta, "idioma", escolha)
        except OSError:
            pass
        self.escrever(T("Idioma: Português. A IA também vai responder em português.",
                        "Language: English. The AI will also answer in English."), "verde")

    # ------------------------------------------------------------------
    def cmd_modelo(self, _args):
        e, cfg, hw = self.s.escolha, self.s.config, self.s.compat.hardware
        ram = hw.ram_total_gb
        for versao in ("normal", "lite"):
            for tipo, lista in ((T("geral", "general"), cfg.geral[versao]), (T("código", "code"), cfg.codigo[versao])):
                if not lista:
                    continue
                self.escrever(f"{versoes.NOMES[versao]} · {tipo}", "ciano")
                for c in lista:
                    if c in (e.modelo_geral, e.modelo_codigo) and e.versao == versao:
                        estado, cor = T("✓ em uso", "✓ in use"), "verde"
                    elif not (self.s.raiz / c.arquivo).is_file():
                        estado, cor = T("não está no HD", "not on the drive"), "cinza"
                    elif c.ram_minima_gb and (ram is None or ram < c.ram_minima_gb - versoes.TOLERANCIA_RAM_GB):
                        estado, cor = T(f"precisa de {c.ram_minima_gb:.0f} GB de RAM",
                                        f"needs {c.ram_minima_gb:.0f} GB of RAM"), "cinza"
                    else:
                        estado, cor = T("disponível", "available"), None
                    self.escrever(f"  {c.nome:<28} {estado}", cor)
        self.escrever(T("Motor: ", "Engine: ") + (e.motor or T("nenhum", "none")), None if e.motor else "amarelo")
        if e.recomendacao.aguenta_moe:
            self.escrever(T("Este PC aguenta o modelo MoE (Qwen3.6 35B-A3B).",
                            "This PC can run the MoE model (Qwen3.6 35B-A3B)."), "cinza")

    def cmd_modo(self, args):
        valor = {"leigo": "leigo", "simples": "leigo", "simple": "leigo",
                 "tecnico": "tecnico", "technical": "tecnico"}.get(args[0] if args else "")
        if valor is None:
            atual = T("leigo", "simple") if self.s.modo == "leigo" else T("técnico", "technical")
            self.escrever(T(f"Modo atual: {atual}. Use /modo leigo ou /modo tecnico.",
                            f"Current mode: {atual}. Use /modo leigo (simple) or /modo tecnico (technical)."))
            return None
        try:
            self.s.definir_modo(valor)
        except OSError as erro:
            self.escrever(T("Não foi possível gravar a preferência: ", "Could not save the preference: ") + str(erro),
                          "vermelho")
            return None
        if valor == "leigo":
            self.escrever(T("Modo leigo: explicações simples, com analogias e sem jargão.",
                            "Simple mode: plain explanations, with analogies and no jargon."), "verde")
        else:
            self.escrever(T("Modo técnico: processos, caminhos, IPs, portas e hashes.",
                            "Technical mode: processes, paths, IPs, ports and hashes."), "verde")

    def cmd_pensamento(self, args):
        if args and args[0] in ("mostrar", "sim", "on", "ligar", "show", "yes"):
            self.cerebro.mostrar_pensamento = True
        elif args and args[0] in ("esconder", "nao", "off", "desligar", "hide", "no"):
            self.cerebro.mostrar_pensamento = False
        elif args:
            self.escrever(T("Use /pensamento mostrar ou /pensamento esconder.",
                            "Use /pensamento show or /pensamento hide."), "amarelo")
            return None
        else:
            self.cerebro.mostrar_pensamento = not self.cerebro.mostrar_pensamento
        if self.cerebro.mostrar_pensamento:
            self.escrever(T("O raciocínio da IA agora aparece.", "The AI reasoning is now shown."), "verde")
        else:
            self.escrever(T("O raciocínio da IA agora fica escondido.", "The AI reasoning is now hidden."), "verde")

    def cmd_som(self, args):
        if args and args[0] in ("ligar", "ligado", "sim", "on", "yes"):
            novo = True
        elif args and args[0] in ("desligar", "desligado", "nao", "off", "no"):
            novo = False
        elif args:
            self.escrever(T("Use /som ligar ou /som desligar.", "Use /som on or /som off."), "amarelo")
            return None
        else:
            novo = not sons.ligado()
        sons.ligar(novo)
        try:
            preferencias.gravar(self.s.pc.pasta, "som", "ligado" if novo else "desligado")
        except OSError:
            pass
        if novo:
            self.escrever(T("Sons LIGADOS: um aviso quando o Nomad pedir confirmação e outro quando terminar uma tarefa.",
                            "Sounds ON: one alert when Nomad asks for confirmation and another when a task ends."),
                          "verde")
            sons.tocar("fim")
        else:
            self.escrever(T("Sons DESLIGADOS.", "Sounds OFF."), "verde")

    def cmd_nova(self, _args):
        self.cerebro.nova_conversa()
        self.escrever(T("Conversa nova: a IA esqueceu o que foi dito antes.",
                        "New conversation: the AI forgot what was said before."), "verde")

    # ------------------------------------- porteiro para ações do usuário --
    def _avaliar(self, proposta: dict) -> str | None:
        """Passa uma ação pedida por um COMANDO (desfazer, restaurar) pelo porteiro. None = permitido."""
        if self.s.porteiro is None:
            return T("as ferramentas estão desligadas neste PC", "tools are disabled on this PC") if os.name == "nt" else None
        d = self.s.porteiro.avaliar(proposta)
        if not d.valida or d.nivel == Nivel.BLOQUEADO:
            return "; ".join(d.motivos) or T("bloqueado pelo porteiro", "blocked by the gatekeeper")
        return None

    def _verificar_destino(self, caminho: str) -> str | None:
        return self._avaliar({"ferramenta": "arquivos", "acao": "criar_pasta", "argumentos": {"caminho": caminho}})

    def _confirmar_sim(self, pergunta_pt: str, pergunta_en: str, linhas: list[str] | None = None) -> bool:
        ponte.descrever(T(pergunta_pt, pergunta_en), linhas or [])
        resposta = self.perguntar(T(pergunta_pt + ' Digite "sim" para confirmar: ',
                                    pergunta_en + ' Type "yes" to confirm: ')).strip().lower()
        return resposta in ("sim", "yes")

    # ------------------------------------------------------- /simular --
    def cmd_simular(self, _args):
        self.cerebro.simulacao = not self.cerebro.simulacao
        if self.cerebro.simulacao:
            self.escrever(T("Modo simulação LIGADO: a IA mostra o que faria, mas nada é executado. "
                            "Digite /simular de novo para desligar.",
                            "Simulation mode ON: the AI shows what it would do, but nothing is run. "
                            "Type /simular again to turn it off."), "ciano")
        else:
            self.escrever(T("Modo simulação DESLIGADO: as ações voltam a ser executadas (com as confirmações de "
                            "sempre).", "Simulation mode OFF: actions run again (with the usual confirmations)."),
                          "verde")

    # ----------------------------------------------------- /quarentena --
    def cmd_quarentena(self, args):
        q = self.ctx.quarentena
        if args and args[0] in ("restaurar", "restore"):
            if len(args) < 2:
                self.escrever(T("Uso: /quarentena restaurar <id>", "Usage: /quarentena restaurar <id>"), "amarelo")
                return None
            alvo = " ".join(args[1:])
            descricao = self._descrever_na_quarentena(alvo)
            if descricao is None:
                self.escrever(T("Esse item não está na quarentena.", "That item is not in quarantine."), "amarelo")
                return None
            self.escrever(T("RESTAURAR DA QUARENTENA", "RESTORE FROM QUARANTINE"), "amarelo")
            self.escrever(descricao)
            self.escrever(T("  Ele foi isolado porque era suspeito. Restaure só se tiver certeza de que é seguro.",
                            "  It was isolated because it was suspicious. Only restore it if you are sure it is safe."),
                          "amarelo")
            if not self._confirmar_sim("Restaurar da quarentena?", "Restore from quarantine?", [
                    descricao.strip(), T("Ele foi isolado porque era suspeito. Restaure só se tiver certeza.",
                                         "It was isolated because it was suspicious. Only restore if you are sure.")]):
                self.escrever(T("Nada foi alterado.", "Nothing was changed."))
                return None
            try:
                r = q.restaurar(alvo, self._verificar_destino)
            except ErroFerramenta as erro:
                self.escrever(str(erro), "vermelho")
                self.registro.registrar("quarentena.restaurar", "erro", origem="usuario", resultado=str(erro))
                return None
            self.historico_acoes.registrar("quarentena.restaurar", r.texto, r.desfazer, "manual")
            self.registro.registrar("quarentena.restaurar", "executada", origem="usuario", aprovado_por="usuario",
                                    argumentos={"id_item": alvo}, resultado=r.texto)
            self.escrever(r.texto, "verde")
            return None
        if args and args[0] in ("apagar", "delete"):
            return self._apagar_da_quarentena(" ".join(args[1:]))
        if args:
            self.escrever(T("Uso: /quarentena, /quarentena restaurar <id> ou /quarentena apagar <id>",
                            "Usage: /quarentena, /quarentena restaurar <id> or /quarentena apagar <id>"), "amarelo")
            return None
        self.escrever(q.listar())
        isolados = [i for i in q.itens() if i.get("estado") == "isolado"]
        if not isolados:
            return None
        if self.janela is None:
            self.escrever(T("Para devolver um arquivo: /quarentena restaurar <id>",
                            "To give a file back: /quarentena restaurar <id>"), "cinza")
            return None
        # Na janela: um botão por arquivo, sem precisar digitar o ID.
        ponte.sugerir([(f"{Path(str(i.get('origem', ''))).name[:30]}", str(i.get("id"))) for i in isolados[-6:]]
                      + [(T("Nenhum", "None"), "")])
        escolhido = self.perguntar(T("Restaurar algum arquivo? ", "Restore any file? ")).strip()
        if escolhido:
            return self.cmd_quarentena(["restaurar", escolhido.lower()])
        return None

    def _descrever_na_quarentena(self, id_item: str) -> str | None:
        """Linha "Arquivo: ..." ou "Pasta: ... (N arquivos)" de um item isolado; None se não estiver lá."""
        q = self.ctx.quarentena
        try:
            chave = q.resolver(id_item)              # aceita o id ou o nome ("Projeto Romeo")
        except ErroFerramenta as e:
            self.escrever(str(e), "amarelo")
            return None
        grupo = [i for i in q.itens() if i.get("grupo_pasta") == chave and i.get("estado") == "isolado"]
        if grupo:
            return T("  Pasta: ", "  Folder: ") + str(grupo[0].get("pasta")) + \
                T(f" ({len(grupo)} arquivo(s))", f" ({len(grupo)} file(s))")
        item = q.item(chave)
        if item is None or item.get("estado") != "isolado":
            return None
        return T("  Arquivo: ", "  File: ") + str(item.get("origem"))

    def _apagar_da_quarentena(self, id_item: str):
        """Só o usuário apaga da quarentena (o arquivo vai para a Lixeira, ainda com a extensão trocada)."""
        q = self.ctx.quarentena
        descricao = self._descrever_na_quarentena(id_item) if id_item else None
        if descricao is None:
            self.escrever(T("Esse item não está na quarentena.", "That item is not in quarantine."), "amarelo")
            return None
        self.escrever(T("APAGAR DA QUARENTENA", "DELETE FROM QUARANTINE"), "amarelo")
        self.escrever(descricao)
        self.escrever(T("  Ele vai para a Lixeira do Windows, ainda com a extensão trocada (não abre com dois cliques).",
                        "  It goes to the Windows Recycle Bin, still with the changed extension (it won't open "
                        "with a double click)."))
        self.escrever(T("  ⚠ O Nomad não consegue desfazer isto. Para recuperar, use a Lixeira do Windows.",
                        "  ⚠ Nomad cannot undo this. To get it back, use the Windows Recycle Bin."), "amarelo")
        if not self._confirmar_sim("Apagar da quarentena?", "Delete from quarantine?", [
                descricao.strip(), T("Vai para a Lixeira do Windows. O Nomad não desfaz isto.",
                                     "It goes to the Windows Recycle Bin. Nomad cannot undo this.")]):
            self.escrever(T("Nada foi alterado.", "Nothing was changed."))
            return None
        try:
            r = q.apagar(id_item, self.ctx.lixeira)
        except ErroFerramenta as erro:
            self.escrever(str(erro), "vermelho")
            self.registro.registrar("quarentena.apagar", "erro", origem="usuario", resultado=str(erro))
            return None
        self.registro.registrar("quarentena.apagar", "executada", origem="usuario", aprovado_por="usuario",
                                argumentos={"id_item": id_item}, resultado=r.texto)
        self.escrever(r.texto, "verde")
        return None

    # ------------------------------------------------------------ /procurar --
    _PROCURAS = {"mineradoras": ("mineradoras.verificar", {}),
                 "ransomware": ("ransomware.verificar", {}),
                 "processos": ("processos.listar", {"ordenar": "cpu", "limite": 15})}

    def cmd_procurar(self, args):
        """Roda uma verificação que só LÊ (as mesmas ferramentas da IA), passando pelo porteiro."""
        tipo = (args[0].lower() if args else "")
        if tipo not in self._PROCURAS:
            self.escrever(T("Use /procurar mineradoras, /procurar ransomware ou /procurar processos.",
                            "Use /procurar mineradoras, /procurar ransomware or /procurar processos."), "amarelo")
            return None
        acao, argumentos = self._PROCURAS[tipo]
        ferramenta, nome = acao.split(".")
        recusa = self._avaliar({"ferramenta": ferramenta, "acao": nome, "argumentos": dict(argumentos),
                                "motivo": "pedido do usuário"})
        if recusa:
            self.escrever(T("O porteiro não permitiu: ", "The gatekeeper did not allow it: ") + recusa, "vermelho")
            return None
        executor = self.cerebro.executores.get(acao)
        if executor is None:
            self.escrever(T("Essa verificação não está disponível neste PC.",
                            "That check is not available on this PC."), "amarelo")
            return None
        inicio = time.monotonic()
        try:
            with self.aguardar(T("procurando", "searching")):
                saida = executor(dict(argumentos))
            texto = saida.texto if isinstance(saida, Resultado) else str(saida)
            situacao = "executada"
        except ErroFerramenta as erro:
            texto, situacao = str(erro), "erro"
        except KeyboardInterrupt:
            texto, situacao = T("Interrompido.", "Interrupted."), "erro"
        except Exception as erro:  # noqa: BLE001 — uma ferramenta nunca derruba o Nomad
            texto, situacao = T("Erro inesperado na verificação", "Unexpected error in the check") \
                + f" ({type(erro).__name__})", "erro"
        self.registro.registrar(acao, situacao, origem="usuario", argumentos=argumentos,
                                tempo_real_s=round(time.monotonic() - inicio, 3), resultado=texto[:300])
        self.escrever(texto, "vermelho" if situacao == "erro" else None)
        return None

    # --------------------------------------------------------------- /fundo --
    def cmd_fundo(self, args):
        """Fundo translúcido do aplicativo (Windows 11, ex.: com o Windhawk). Vale ao abrir o Nomad de novo."""
        opcoes = {"ligado": "ligado", "ligar": "ligado", "on": "ligado",
                  "desligado": "desligado", "desligar": "desligado", "off": "desligado"}
        escolha = opcoes.get(args[0].lower()) if args else None
        if escolha is None:
            atual = aparencia.ler_preferencia(self.s.raiz) or T("não escolhido (segue o Windows)",
                                                                  "not chosen (follows Windows)")
            self.escrever(T(f"Fundo translúcido: {atual}. Use /fundo ligado ou /fundo desligado.",
                            f"Translucent background: {atual}. Use /fundo ligado or /fundo desligado."))
            return None
        try:
            aparencia.gravar_preferencia(self.s.raiz, escolha)
        except OSError:
            self.escrever(T("Não foi possível guardar a escolha.", "Could not save the choice."), "vermelho")
            return None
        self.escrever(T(f"Fundo translúcido: {escolha}. Vale quando o Nomad abrir de novo.",
                        f"Translucent background: {escolha}. Takes effect when Nomad opens again."), "verde")
        return None

    # ------------------------------------------- /desfazer e /historico --
    def _desfazer(self, entradas: list) -> None:
        """Desfaz as entradas (da mais nova para a mais antiga), com porteiro e confirmação."""
        planos = []
        for e in sorted(entradas, key=lambda x: x.data, reverse=True):
            try:
                inv = inverso(e, self.ctx.lixeira, self.ctx.quarentena)
            except ErroFerramenta as erro:
                self.escrever(f"[–] {e.resumo}: {erro}", "amarelo")
                continue
            recusa = next((r for r in (self._avaliar(p) for p in inv.propostas) if r), None)
            if recusa:
                self.escrever(T(f"[✗] {e.resumo}: o porteiro não permite desfazer ({recusa})",
                                f"[✗] {e.resumo}: the gatekeeper does not allow undoing it ({recusa})"), "vermelho")
                continue
            planos.append((e, inv))
        if not planos:
            self.escrever(T("Nada foi desfeito.", "Nothing was undone."))
            return
        self.escrever(T("DESFAZER", "UNDO"), "amarelo")
        for _e, inv in planos:
            self.escrever(f"  - {inv.descricao}")
        if not self._confirmar_sim("Desfazer?", "Undo?", [inv.descricao for _e, inv in planos][:5]):
            self.escrever(T("Nada foi alterado.", "Nothing was changed."))
            return
        for e, inv in planos:
            try:
                texto = inv.executar()
            except (ErroFerramenta, OSError) as erro:
                self.escrever(f"[✗] {inv.descricao}: {erro}", "vermelho")
                self.registro.registrar(e.acao, "desfazer_falhou", origem="usuario", resultado=str(erro))
                continue
            self.historico_acoes.marcar_desfeito(e.id)
            self.registro.registrar(e.acao, "desfeita", origem="usuario", aprovado_por="usuario", resumo=e.resumo,
                                    resultado=texto)
            self.escrever(f"[✓] {texto}", "verde")

    def cmd_desfazer(self, _args):
        pendentes = [e for e in self.historico_acoes.entradas() if not e.desfeito]
        if not pendentes:
            self.escrever(T("Não há nada para desfazer.", "There is nothing to undo."))
            return None
        self._desfazer([pendentes[-1]])

    def cmd_historico(self, args):
        if args and args[0] in ("desfazer", "undo", "pedido", "request") and len(args) > 1:
            # Pela aba Histórico do aplicativo: pelo identificador (não pelo número da lista, que muda).
            todas = self.historico_acoes.entradas()
            if args[0] in ("desfazer", "undo"):
                escolhidas = [e for e in todas if e.id == args[1]]
            else:
                escolhidas = [e for e in todas if e.grupo == args[1]]
            escolhidas = [e for e in escolhidas if not e.desfeito]
            if not escolhidas:
                self.escrever(T("Não há nada para desfazer aí (já foi desfeito ou não existe).",
                                "There is nothing to undo there (already undone or not found)."), "amarelo")
                return None
            self._desfazer(escolhidas)
            return None
        entradas = self.historico_acoes.entradas()[-40:]
        if not entradas:
            self.escrever(T("Nenhuma ação que altera arquivos foi feita ainda neste PC.",
                            "No action that changes files has been done on this PC yet."))
            return None
        grupos: dict[str, int] = {}
        for e in entradas:
            grupos.setdefault(e.grupo, len(grupos) + 1)
        self.escrever(T("HISTÓRICO (mais recentes no fim)", "HISTORY (newest at the end)"), "ciano")
        for n, e in enumerate(entradas, 1):
            estado = T("  [desfeito]", "  [undone]") if e.desfeito else ""
            self.escrever(f"  {n:>2}. " + T("pedido", "request") + f" {grupos[e.grupo]:<3} {e.data[5:16].replace('T', ' ')}  "
                          f"{e.resumo}{estado}", "cinza" if e.desfeito else None)
        ultimos = [(n, e) for n, e in enumerate(entradas, 1) if not e.desfeito][-6:]
        ponte.sugerir([(f"{n}. {e.resumo[:28]}", str(n)) for n, e in reversed(ultimos)]
                      + [(T("Sair", "Leave"), "")])
        resposta = self.perguntar(T("Número para desfazer, P<n> para desfazer o pedido inteiro, Enter para sair: ",
                                    "Number to undo, P<n> to undo the whole request, Enter to leave: ")).strip().lower()
        if not resposta:
            return None
        if resposta.startswith(("p", "r")) and resposta[1:].isdigit():
            numero = int(resposta[1:])
            escolhidas = [e for e in entradas if grupos[e.grupo] == numero and not e.desfeito]
        elif resposta.isdigit() and 1 <= int(resposta) <= len(entradas):
            escolhidas = [entradas[int(resposta) - 1]]
        else:
            self.escrever(T("Opção inválida.", "Invalid option."), "amarelo")
            return None
        escolhidas = [e for e in escolhidas if not e.desfeito]
        if not escolhidas:
            self.escrever(T("Isso já foi desfeito.", "That was already undone."), "amarelo")
            return None
        self._desfazer(escolhidas)

    # ------------------------------------------------------------ /logs --
    def cmd_logs(self, _args):
        pasta = self.s.pc.pasta / "logs"
        arquivos = sorted(p for p in pasta.glob("*") if p.is_file() and not p.is_symlink()) if pasta.is_dir() else []
        self.escrever(T(f"Registros deste PC ({self.s.pc.nome}): {len(arquivos)} arquivo(s) em {pasta}",
                        f"Logs of this PC ({self.s.pc.nome}): {len(arquivos)} file(s) in {pasta}"))
        resposta = self.perguntar(T("[1] Exportar  [2] Apagar  (Enter cancela): ",
                                    "[1] Export  [2] Delete  (Enter cancels): ")).strip()
        if resposta == "1":
            ponte.sugerir(seletor="pasta")
            destino = Path(self.perguntar(T("Pasta para onde exportar (ex.: F:\\): ",
                                            "Folder to export to (e.g. F:\\): ")).strip().strip('"'))
            if not destino.is_absolute() or not destino.is_dir():
                self.escrever(T("Pasta inválida.", "Invalid folder."), "amarelo")
                return None
            import zipfile
            from datetime import datetime
            nome = destino / f"NOMAD_logs_{self.s.pc.id}_{datetime.now():%Y%m%d_%H%M%S}.zip"
            try:
                with zipfile.ZipFile(nome, "x", zipfile.ZIP_DEFLATED) as z:
                    for p in arquivos:
                        z.write(p, f"logs/{p.name}")
                    for extra in ("historico.jsonl", "consentimentos.jsonl", "compatibilidade.json", "desempenho.json"):
                        p = self.s.pc.pasta / extra
                        if p.is_file() and not p.is_symlink():
                            z.write(p, extra)
            except OSError as erro:
                self.escrever(T("Não foi possível exportar: ", "Could not export: ") + str(erro), "vermelho")
                return None
            self.registro.registrar("logs.exportar", "executada", origem="usuario", resultado=str(nome))
            self.escrever(T("✓ Exportado para ", "✓ Exported to ") + str(nome), "verde")
        elif resposta == "2":
            self.escrever(T("Os registros de ações e do motor deste PC serão APAGADOS do HD (não vão para a Lixeira).",
                            "This PC's action and engine logs will be DELETED from the drive (not to the Recycle Bin)."),
                          "vermelho")
            confirmacao = self.perguntar(T("Para confirmar, digite APAGAR LOGS: ",
                                           "To confirm, type DELETE LOGS: ")).strip().upper()
            if confirmacao not in ("APAGAR LOGS", "DELETE LOGS"):
                self.escrever(T("Nada foi apagado.", "Nothing was deleted."))
                return None
            apagados, em_uso = 0, 0
            for p in arquivos:
                try:
                    p.unlink()
                    apagados += 1
                except OSError:
                    em_uso += 1
            self.registro.registrar("logs.apagar", "executada", origem="usuario",
                                    resultado=f"{apagados} arquivo(s) apagado(s)")
            self.escrever(T(f"✓ {apagados} arquivo(s) de registro apagado(s).", f"✓ {apagados} log file(s) deleted.")
                          + (T(f" {em_uso} em uso (ex.: o log do motor) ficaram.",
                               f" {em_uso} in use (e.g. the engine log) were kept.") if em_uso else ""), "verde")
        else:
            self.escrever(T("Nada foi feito.", "Nothing was done."))

    def cmd_atualizar(self, _args):
        """Mesmo código do programa Atualizar Nomad (atualizador.py)."""
        r = atualizador.Atualizador(self.s.raiz, self.perguntar, self.escrever, pc_id=self.s.pc.id,
                                    manifesto=self.s.manifesto, protecao=self.s.protecao).menu(self._bruto)
        return SAIR if r == atualizador.FECHAR else None


def executar_chat(sessao: Sessao, perguntar: Callable[[str], str] = input,
                  mostrar: Callable[[str], None] = print) -> int:
    from . import ponte
    return Chat(sessao, perguntar, mostrar, janela=ponte.atual()).executar()

