"""
Interface de chat do Nomad no terminal.

- Abre com o banner da edição escolhida no menu (nomad-P, nomad-L ou nomad-D)
  e, se houver problemas, avisos curtos abaixo dele.
- Prompt "nomad-P> ", "nomad-L> " ou "nomad-D> ", cada um na cor da edição
  (vermelho no Modo de Emergência).
- Linhas que começam com "/" são COMANDOS INTERNOS, tratados aqui em código.
  Eles só podem ser acionados pelo usuário, nunca pelo LLM.
- Os comandos de manutenção só existem no nomad-D, e o nomad-D só existe na
  distribuição de desenvolvedor (distribuicao.py). Não há senha: nenhum
  comando cria uma versão oficial (isso só o GitHub do autor faz).
- /proteger e /destravar só existem no modo portátil (HD); no app instalado
  não fazem sentido (local.py).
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

from . import (atualizacao, baixador, banner, chave_publica, desempenho, distribuicao, edicoes, idioma, integridade, local,
               preferencias, primeira_abertura, protecao_hd, reparo, sons, terminal, versoes)
from .catalogo import Nivel
from .cerebro import Cerebro
from .ferramentas import ErroFerramenta, contexto_padrao, criar_executores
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

    @property
    def desenvolvedor(self) -> bool:
        return self.nome in distribuicao.COMANDOS_DE_MANUTENCAO

    def existe(self, raiz: Path) -> bool:
        """Comandos de manutenção só na distribuição de desenvolvedor; NTFS só no modo portátil."""
        if self.nome in distribuicao.COMANDOS_DE_MANUTENCAO and not distribuicao.DESENVOLVEDOR:
            return False
        if self.nome in ("/proteger", "/destravar") and local.instalado(raiz):
            return False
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
    Comando("/atualizar", "atualiza o Nomad e baixa arquivos que estiverem faltando",
            "updates Nomad and downloads missing files", uso="/atualizar [link do GitHub ou arquivo]"),
    Comando("/quarentena", "lista e restaura arquivos isolados", "lists and restores isolated files",
            uso="/quarentena [restaurar <id>]"),
    Comando("/simular", "liga ou desliga o modo simulação (mostra sem executar)",
            "turns simulation mode on or off (shows without running)"),
    Comando("/desfazer", "desfaz a última ação", "undoes the last action"),
    Comando("/historico", "ações feitas e o que dá para desfazer", "actions taken and what can be undone"),
    Comando("/limpar", "limpa a tela", "clears the screen"),
    Comando("/sair", "fecha o Nomad", "closes Nomad"),
    # --- só no nomad-D (distribuição de desenvolvedor) ---
    Comando("/assinar_manifesto", "aceita os arquivos atuais (manifesto SEM assinatura: versão não oficial)",
            "accepts the current files (manifest WITHOUT signature: unofficial version)"),
    Comando("/proteger", "aplica as permissões NTFS no HD", "applies the NTFS permissions to the drive"),
    Comando("/destravar", "remove as permissões NTFS (para atualizar o Nomad)",
            "removes the NTFS permissions (to update Nomad)"),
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


@dataclass(frozen=True)
class Destino:
    """Onde a atualização vai ser aplicada."""
    raiz: Path
    versao: str
    local: bool                    # True = este Nomad (que está aberto)
    manifesto: object = None       # manifesto do destino
    faltando: tuple = ()           # arquivos do manifesto do destino que sumiram (reparo.Esperado)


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

    @staticmethod
    def _liberar_desenvolvedor() -> bool:
        return distribuicao.DESENVOLVEDOR    # sem senha: o nomad-D só existe na distribuição de desenvolvedor

    @property
    def dev(self) -> bool:
        return self.s.edicao.desenvolvedor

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
        return {"nome": NOME, "versao": VERSAO, "edicao": ed.nome, "cor": "vermelho" if self.s.emergencia else ed.cor,
                "oficial": self.s.assinatura == "oficial", "idioma": "en" if idioma.ingles() else "pt",
                "modo": self.s.modo, "ia": ia}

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
        """A IA falhou ou ficou lenta: nomad-P → nomad-L → nomad-0 (no nomad-D, só a IA desce)."""
        anterior = (self.s.escolha.versao, self.s.escolha.modelo_geral)
        abaixo = versoes.versao_abaixo(self.s.escolha.versao)
        if self.dev:
            self.s.versao_ia_dev = abaixo
            self.s.reescolher_versao()
        else:
            self.s.definir_edicao("l" if abaixo == "lite" else "0")
        self._depois_de_trocar(anterior)

    def _oferecer_descer(self, motivo: str) -> None:
        self.escrever(motivo, "vermelho")
        abaixo = versoes.versao_abaixo(self.s.escolha.versao)
        if abaixo is None:
            return
        if self.dev:
            destino = T("a IA ", "the ") + self._nome_ia(abaixo) + T("", " AI")
        else:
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
        """Comandos que existem nesta edição (os de manutenção só no nomad-D)."""
        return {n: c for n, c in POR_NOME.items() if c.existe(self.s.raiz) and (self.dev or not c.desenvolvedor)}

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
            if c.etapa is None and not c.desenvolvedor and not c.apelido_de:
                self.escrever(f"  {(c.uso or c.nome):<44} {c.descricao}")
        if self.dev:
            self.escrever()
            self.escrever(T("DESENVOLVEDOR (nomad-D)", "DEVELOPER (nomad-D)"), "magenta")
            for c in existentes:
                if c.etapa is None and c.desenvolvedor:
                    self.escrever(f"  {(c.uso or c.nome):<44} {c.descricao}")
        self.escrever()
        self.escrever(T("Chegam nas próximas etapas:", "Coming in the next stages:"), "cinza")
        for c in existentes:
            if c.etapa is not None and (self.dev or not c.desenvolvedor):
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
                              self.escrever, self._liberar_desenvolvedor, alternar_idioma)
        if codigo is None or codigo == self.s.edicao_codigo:
            self.escrever(T("Nada foi alterado.", "Nothing was changed."), "cinza")
            return None
        anterior = (e.versao, e.modelo_geral)
        primeira_abertura.oferecer(self.s, codigo, self.perguntar, self.escrever)   # falta o modelo? oferece baixar
        self.s.versao_ia_dev = None
        self.s.definir_edicao(codigo)
        self._depois_de_trocar(anterior)
        self.abrir()

    # ---------------------------------------------------------- /baixar --
    def cmd_baixar(self, _args):
        """Baixa o motor e o modelo que faltam para a edição em uso (mesmo fluxo da primeira abertura)."""
        codigo = self.s.edicao_codigo
        if codigo == "0":
            self.escrever(T("O nomad-0 não usa IA. Para usar a IA, escolha o nomad-P ou o nomad-L com /versao.",
                            "nomad-0 does not use AI. To use the AI, choose nomad-P or nomad-L with /versao."))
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
        if self.dev:
            self.escrever(T("Para trocar modelos, edite nomad/modelos.json e rode /assinar_manifesto.",
                            "To change models, edit nomad/modelos.json and run /assinar_manifesto."), "cinza")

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

    def _confirmar_sim(self, pergunta_pt: str, pergunta_en: str) -> bool:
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
            item = q.item(args[1])
            if item is None or item.get("estado") != "isolado":
                self.escrever(T("Esse item não está na quarentena.", "That item is not in quarantine."), "amarelo")
                return None
            self.escrever(T("RESTAURAR DA QUARENTENA", "RESTORE FROM QUARANTINE"), "amarelo")
            self.escrever(T("  Arquivo: ", "  File: ") + str(item.get("origem")))
            self.escrever(T("  Ele foi isolado porque era suspeito. Restaure só se tiver certeza de que é seguro.",
                            "  It was isolated because it was suspicious. Only restore it if you are sure it is safe."),
                          "amarelo")
            if not self._confirmar_sim("Restaurar?", "Restore?"):
                self.escrever(T("Nada foi alterado.", "Nothing was changed."))
                return None
            try:
                r = q.restaurar(args[1], self._verificar_destino)
            except ErroFerramenta as erro:
                self.escrever(str(erro), "vermelho")
                self.registro.registrar("quarentena.restaurar", "erro", origem="usuario", resultado=str(erro))
                return None
            self.historico_acoes.registrar("quarentena.restaurar", r.texto, r.desfazer, "manual")
            self.registro.registrar("quarentena.restaurar", "executada", origem="usuario", aprovado_por="usuario",
                                    argumentos={"id_item": args[1]}, resultado=r.texto)
            self.escrever(r.texto, "verde")
            return None
        if args:
            self.escrever(T("Uso: /quarentena ou /quarentena restaurar <id>",
                            "Usage: /quarentena or /quarentena restaurar <id>"), "amarelo")
            return None
        self.escrever(q.listar())
        if any(i.get("estado") == "isolado" for i in q.itens()):
            self.escrever(T("Para devolver um arquivo: /quarentena restaurar <id>",
                            "To give a file back: /quarentena restaurar <id>"), "cinza")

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
        if not self._confirmar_sim("Desfazer?", "Undo?"):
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

    def cmd_historico(self, _args):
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

    # -------------------------------------------------------- só no nomad-D --
    def cmd_logs(self, _args):
        pasta = self.s.pc.pasta / "logs"
        arquivos = sorted(p for p in pasta.glob("*") if p.is_file() and not p.is_symlink()) if pasta.is_dir() else []
        self.escrever(T(f"Registros deste PC ({self.s.pc.nome}): {len(arquivos)} arquivo(s) em {pasta}",
                        f"Logs of this PC ({self.s.pc.nome}): {len(arquivos)} file(s) in {pasta}"))
        resposta = self.perguntar(T("[1] Exportar  [2] Apagar  (Enter cancela): ",
                                    "[1] Export  [2] Delete  (Enter cancels): ")).strip()
        if resposta == "1":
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

    # -------------------------------------------------------- só no nomad-D --
    def cmd_assinar_manifesto(self, _args):
        barra = terminal.BarraProgresso(T("Calculando", "Calculating"))
        try:
            assinou = integridade.assinar(self.s.raiz, self.perguntar, self.mostrar, progresso=barra)
        except integridade.ErroIntegridade as erro:
            barra.fim()
            self.escrever(T("Não foi possível assinar: ", "Could not sign: ") + str(erro), "vermelho")
            return None
        barra.fim()
        if assinou:
            self.s.manifesto = integridade.carregar_manifesto(self.s.raiz)
            self.escrever(T("Manifesto atualizado. Na próxima abertura, o Nomad confere tudo de novo.",
                            "Manifest updated. Next time it opens, Nomad checks everything again."), "verde")

    def cmd_proteger(self, _args):
        try:
            protecao_hd.aplicar_protecao(self.s.raiz, self.escrever)
        except protecao_hd.ErroProtecao as erro:
            self.escrever(T("Não foi possível proteger: ", "Could not protect: ") + str(erro), "vermelho")
        self.s.protecao = protecao_hd.estado_protecao(self.s.raiz)
        self.escrever(T("Proteção do HD: ", "Drive protection: ") + self.s.protecao)

    def cmd_destravar(self, _args):
        resposta = self.perguntar(T("Isso deixa o Nomad gravável por qualquer programa até você rodar /proteger. "
                                    "Continuar? [S/N] ",
                                    "This lets any program write to Nomad until you run /proteger. Continue? [Y/N] "))
        if not sim(resposta):
            self.escrever(T("Nada foi alterado.", "Nothing was changed."))
            return None
        try:
            protecao_hd.remover_protecao(self.s.raiz, self.escrever)
        except protecao_hd.ErroProtecao as erro:
            self.escrever(T("Não foi possível: ", "Could not do it: ") + str(erro), "vermelho")
        self.s.protecao = protecao_hd.estado_protecao(self.s.raiz)
        self.escrever(T("Proteção do HD: ", "Drive protection: ") + self.s.protecao)

    def _aviso_nao_oficial(self) -> None:
        for linha in (T("ATENÇÃO: VERSÃO NÃO OFICIAL.", "WARNING: UNOFFICIAL VERSION."),
                      T("Ela não foi criada nem assinada pelo autor do Nomad (brunovrl08).",
                        "It was not created or signed by the author of Nomad (brunovrl08)."),
                      T("Pode ter sido alterada para remover as proteções, espionar ou apagar arquivos.",
                        "It may have been changed to remove protections, spy or delete files."),
                      T("Só continue se você confia totalmente em quem enviou.",
                        "Only continue if you fully trust whoever sent it.")):
            self.escrever(terminal.estilo(linha, "negrito", "italico", "vermelho"))

    def _escolher_destino(self) -> Destino | None:
        """Pergunta se a atualização é neste Nomad ou numa outra cópia (ex.: outro HD)."""
        from . import VERSAO
        self.escrever(T("Onde o Nomad vai ser atualizado?", "Where should Nomad be updated?"), "ciano")
        self.escrever(T(f"  [1] Aqui, neste Nomad ({self.s.raiz})", f"  [1] Here, this Nomad ({self.s.raiz})"))
        self.escrever(T("  [2] Em outro local (outro HD ou outra pasta)", "  [2] Somewhere else (another drive or folder)"))
        resposta = self.perguntar(T("Escolha [1/2] (Enter = 1): ", "Choose [1/2] (Enter = 1): ")).strip()
        if resposta in ("", "1"):
            return Destino(self.s.raiz, VERSAO, True, self.s.manifesto)
        if resposta != "2":
            self.escrever(T("Opção inválida. Nada foi feito.", "Invalid option. Nothing was done."), "amarelo")
            return None
        caminho = self.perguntar(T("Caminho da pasta do Nomad a atualizar (ex.: E:\\NOMAD): ",
                                   "Path of the Nomad folder to update (e.g. E:\\NOMAD): "))
        try:
            raiz = atualizacao.localizar_nomad(caminho)
        except atualizacao.ErroAtualizacao as erro:
            self.escrever(T("Não foi possível: ", "Could not do it: ") + str(erro), "vermelho")
            return None
        try:
            if raiz.samefile(self.s.raiz):
                return Destino(self.s.raiz, VERSAO, True, self.s.manifesto)
        except OSError:
            pass
        # A cópia de destino precisa estar íntegra: o manifesto dela vai ser refeito no fim,
        # e um arquivo adulterado (motor, Python...) seria "aprovado" junto. Arquivos só FALTANDO
        # são aceitos: o /atualizar tenta baixá-los da versão oficial, conferindo o hash.
        try:
            manifesto = integridade.carregar_manifesto(raiz)
            barra = terminal.BarraProgresso(T("Verificando o Nomad de destino", "Checking the target Nomad"))
            resultado = integridade.verificar(raiz, manifesto, modo="inicio", progresso=barra)
            barra.fim()
            versao = atualizacao.versao_instalada(raiz)
        except (integridade.ErroIntegridade, atualizacao.ErroAtualizacao) as erro:
            self.escrever(T(f"O Nomad em {raiz} não pode ser atualizado daqui: {erro}",
                            f"The Nomad in {raiz} cannot be updated from here: {erro}"), "vermelho")
            return None
        removidos = [p.caminho for p in resultado.problemas if p.tipo == "removido"]
        if len(removidos) != len(resultado.problemas):
            self.escrever(T(f"O Nomad em {raiz} falhou na verificação de integridade "
                            f"({len(resultado.problemas)} problema(s)). Nada foi feito.",
                            f"The Nomad in {raiz} failed the integrity check "
                            f"({len(resultado.problemas)} problem(s)). Nothing was done."), "vermelho")
            for linha in integridade.relatorio_problemas(resultado)[:10]:
                self.escrever(linha, "vermelho")
            self.escrever(T("Abra aquele Nomad e resolva antes (ou copie-o de novo de uma fonte confiável).",
                            "Open that Nomad and fix it first (or copy it again from a trusted source)."), "amarelo")
            return None
        faltando = tuple(reparo.esperados_do_manifesto(manifesto, removidos))
        self.escrever(T(f"Destino: {raiz} · versão {versao} · íntegro", f"Target: {raiz} · version {versao} · intact")
                      + (T(f" (faltam {len(faltando)} arquivo(s))", f" ({len(faltando)} file(s) missing)")
                         if faltando else ""), "verde" if not faltando else "amarelo")
        return Destino(raiz, versao, False, manifesto, faltando)

    def _obter_pacote(self, origem: str, so_pacotes: bool) -> tuple[bytes, list | None]:
        """Lê (arquivo .nomad/.zip do PC) ou baixa do GitHub (repositório: a versão mais nova; ou o link
        direto de um arquivo de Release). Devolve (bytes, arquivos da mesma Release ou None)."""
        local = Path(origem)
        if local.is_absolute():
            if not local.is_file() or local.suffix.lower() not in (".nomad", ".zip"):
                raise atualizacao.ErroAtualizacao(T("o arquivo não existe ou não é .nomad/.zip",
                                                    "the file does not exist or is not .nomad/.zip"))
            if local.stat().st_size > atualizacao.TAMANHO_MAXIMO_PACOTE:
                raise atualizacao.ErroAtualizacao(T("arquivo grande demais para ser o Nomad",
                                                    "file too large to be Nomad"))
            return local.read_bytes(), None
        alvo = atualizacao.ler_alvo(origem)
        itens = None
        url = alvo.url_arquivo
        if url is None:
            self.escrever(T(f"Procurando a versão mais nova em {alvo.fonte.texto}...",
                            f"Looking for the newest version in {alvo.fonte.texto}..."), "cinza")
            todos = atualizacao.listar_versoes(alvo.fonte)
            item = atualizacao.escolher_mais_nova(todos, so_pacotes)
            if item is None:
                raise atualizacao.ErroNaoENomad(
                    T("o repositório não tem nenhuma versão do Nomad publicada (arquivos NOMAD_<versão>",
                      "the repository has no published Nomad version (files NOMAD_<version>")
                    + (".nomad" if so_pacotes else T(".nomad ou .zip", ".nomad or .zip")) + T(" nas Releases).",
                                                                                         " in Releases)."))
            self.escrever(T("Versão mais nova: ", "Newest version: ") + f"{item.versao} ({item.nome})")
            itens, url = atualizacao.da_mesma_versao(todos, item), item.url
        barra = terminal.BarraProgresso(T("Baixando", "Downloading"))
        try:
            return atualizacao.baixar_arquivo(url, barra), itens
        finally:
            barra.fim()

    def _so_no_desenvolvedor(self) -> bool:
        if self.dev:
            return True
        self.escrever(T("Versões não oficiais só podem ser instaladas pelo nomad-D (desenvolvedor). Nada foi feito.",
                        "Unofficial versions can only be installed from nomad-D (developer). Nothing was done."),
                      "amarelo")
        return False

    def cmd_atualizar(self, _args):
        destino = self._escolher_destino()
        if destino is None:
            return None
        oficial = atualizacao.fonte_oficial(self.s.raiz)
        origem = self._bruto.strip().strip('"')
        do_link_oficial = False
        if not origem:
            resposta = self.perguntar(T("Deseja baixar a versão OFICIAL do Nomad (requer internet)? [S/N] ",
                                        "Download the OFFICIAL Nomad version (requires internet)? [Y/N] "))
            if sim(resposta):
                if oficial is None:
                    self.escrever(T("A fonte oficial não está configurada nesta cópia do Nomad "
                                    "(nomad/fonte_oficial.json). Nada foi feito.",
                                    "The official source is not set in this copy of Nomad "
                                    "(nomad/fonte_oficial.json). Nothing was done."), "amarelo")
                    return None
                origem, do_link_oficial = oficial.texto, True
                self.escrever(T(f"Origem: versão oficial do Nomad no GitHub ({oficial.texto}).",
                                f"Source: official Nomad version on GitHub ({oficial.texto})."), "cinza")
            else:
                if not self._so_no_desenvolvedor():
                    return None
                self._aviso_nao_oficial()
                origem = self.perguntar(T("Link do GitHub da versão NÃO OFICIAL ou caminho completo do arquivo "
                                          "(Enter cancela): ",
                                          "GitHub link to the UNOFFICIAL version or full file path "
                                          "(Enter cancels): ")).strip().strip('"')
                if not origem:
                    self.escrever(T("Atualização cancelada. Nada foi feito.", "Update cancelled. Nothing was done."))
                    return None
        else:
            try:
                do_link_oficial = (not Path(origem).is_absolute()
                                   and atualizacao.ler_alvo(origem).fonte.mesma(oficial))
            except atualizacao.ErroAtualizacao:
                do_link_oficial = False

        try:
            dados, itens_pasta = self._obter_pacote(origem, so_pacotes=do_link_oficial)
            aberto = atualizacao.abrir(dados, chave_publica.CHAVE_PUBLICA_PACOTES)
        except atualizacao.ErroNaoENomad as erro:
            self.escrever(terminal.estilo(T("NADA FOI INSTALADO: ", "NOTHING WAS INSTALLED: "), "negrito", "vermelho")
                          + str(erro))
            return None
        except (atualizacao.ErroAtualizacao, OSError) as erro:
            self.escrever(T("Não foi possível atualizar: ", "Could not update: ") + str(erro), "vermelho")
            return None
        conteudo = aberto.conteudo
        if do_link_oficial and not aberto.oficial:
            self.escrever(terminal.estilo(T("NADA FOI INSTALADO: o arquivo do link oficial NÃO tem a assinatura "
                                            "oficial.", "NOTHING WAS INSTALLED: the file at the official link does "
                                            "NOT have the official signature."), "negrito", "vermelho"))
            self.escrever(T("Ele pode ter sido trocado por outra pessoa (conta do GitHub invadida?). "
                            "Não use esse arquivo e avise o autor do Nomad.",
                            "It may have been replaced by someone else (hacked GitHub account?). "
                            "Do not use this file and tell the author of Nomad."), "vermelho")
            return None

        nova, atual = atualizacao.versao_tupla(conteudo.versao), atualizacao.versao_tupla(destino.versao)
        atualizar_codigo = atual is None or nova > atual
        if not atualizar_codigo:
            if nova == atual:
                self.escrever(T(f"O Nomad já está na versão mais recente ({destino.versao}).",
                                f"Nomad is already on the latest version ({destino.versao})."), "verde")
            else:
                self.escrever(T(f"O pacote tem a versão {conteudo.versao}, mais antiga que a instalada "
                                f"({destino.versao}). Por segurança, o Nomad não volta para versões antigas.",
                                f"The package has version {conteudo.versao}, older than the installed one "
                                f"({destino.versao}). For safety, Nomad never goes back to older versions."), "amarelo")
            if not aberto.oficial:
                return None
        elif aberto.oficial:
            self.escrever(T("✓ Versão OFICIAL: assinatura do autor conferida.",
                            "✓ OFFICIAL version: author's signature verified."), "verde")
        else:
            if not self._so_no_desenvolvedor():
                return None
            self._aviso_nao_oficial()
            self.escrever(T(f"O arquivo contém o Nomad versão {conteudo.versao}, mas SEM a assinatura oficial.",
                            f"The file contains Nomad version {conteudo.versao}, but WITHOUT the official "
                            "signature."), "vermelho")
            confirmacao = self.perguntar(T("Para aceitar o risco, digite NAO OFICIAL: ",
                                           "To accept the risk, type NOT OFFICIAL: ")).strip().upper()
            if confirmacao not in ("NAO OFICIAL", "NÃO OFICIAL", "NOT OFFICIAL"):
                self.escrever(T("Atualização cancelada. Nada foi alterado.", "Update cancelled. Nothing was changed."))
                return None

        # Arquivos faltando: só com a lista ASSINADA da versão oficial (ou o manifesto do próprio destino).
        faltas: list = []
        if aberto.oficial:
            esperados = reparo.esperados_do_pacote(conteudo, aberto.extras, incluir_codigo=nova == atual)
            faltas = reparo.faltando(destino.raiz, [*esperados, *destino.faltando])
        elif destino.faltando:
            self.escrever(T("Arquivos faltando só são recuperados pela versão oficial.",
                            "Missing files are only recovered from the official version."), "amarelo")
        return self._aplicar_atualizacao(destino, aberto, origem, do_link_oficial, atualizar_codigo, faltas, itens_pasta)

    def _escolher_faltas(self, faltas: list) -> list:
        """Mostra o que falta e deixa o usuário escolher o que baixar."""
        total = sum(f.tamanho for f in faltas)
        self.escrever(T(f"ARQUIVOS FALTANDO ({len(faltas)}) · {reparo.tamanho_legivel(total)}",
                        f"MISSING FILES ({len(faltas)}) · {reparo.tamanho_legivel(total)}"), "amarelo")
        for f in faltas:
            self.escrever(f"  {f.caminho}  ({reparo.tamanho_legivel(f.tamanho)})")
        self.escrever(T("Cada arquivo é conferido com a assinatura oficial antes de ser colocado no HD.",
                        "Each file is checked against the official signature before going onto the drive."), "cinza")
        resposta = self.perguntar(T("Baixar? [S] Todos  [E] Escolher um por um  [N] Nenhum: ",
                                    "Download? [Y] All  [E] Choose one by one  [N] None: ")).strip().lower()
        if resposta in ("s", "sim", "y", "yes"):
            return list(faltas)
        if resposta in ("e", "escolher", "choose"):
            escolhidos = []
            for f in faltas:
                if sim(self.perguntar(f"  {f.caminho} ({reparo.tamanho_legivel(f.tamanho)})? [S/N] ")):
                    escolhidos.append(f)
            return escolhidos
        return []

    def _aplicar_atualizacao(self, destino: Destino, aberto, origem: str, do_link_oficial: bool,
                             atualizar_codigo: bool, faltas: list, itens_pasta):
        conteudo = aberto.conteudo
        plano = None
        if atualizar_codigo:
            plano = atualizacao.planejar(destino.raiz, conteudo, destino.versao)
            self.escrever(T("Atualização ", "Update ") + f"{plano.versao_atual} → {plano.versao_nova}"
                          + ("" if destino.local else f"  ({destino.raiz})"), "ciano")
            for pt, en, itens in (("alterados", "changed", plano.alterados), ("novos", "new", plano.adicionados),
                                  ("removidos", "removed", plano.removidos)):
                if itens:
                    self.escrever(T(f"  Arquivos {pt}", f"  Files {en}") + f" ({len(itens)}): " + ", ".join(itens[:8])
                                  + (T(f" e mais {len(itens) - 8}", f" and {len(itens) - 8} more")
                                     if len(itens) > 8 else ""))
            self.escrever(T("  Motor, modelos, logs, quarentena e configurações não serão tocados.",
                            "  Engine, models, logs, quarantine and settings will not be touched."), "cinza")
            if distribuicao.DESENVOLVEDOR and destino.local and atualizacao.eh_pacote_publico(conteudo):
                self.escrever(T("  ⚠ Este pacote é a versão PÚBLICA: esta cópia perde o nomad-D e os comandos de "
                                "manutenção. A sua versão de desenvolvedor se atualiza pelo construir.py.",
                                "  ⚠ This package is the PUBLIC version: this copy loses nomad-D and the "
                                "maintenance commands. Your developer version is updated with construir.py."),
                              "amarelo")
            confirmacao = self.perguntar(T("Para atualizar, digite ATUALIZAR: ", "To update, type UPDATE: ")).strip()
            if confirmacao not in ("ATUALIZAR", "UPDATE"):
                self.escrever(T("Atualização cancelada. Nada foi alterado.", "Update cancelled. Nothing was changed."))
                return None
        if faltas:
            faltas = self._escolher_faltas(faltas)
        elif not atualizar_codigo:
            self.escrever(T("Nenhum arquivo do Nomad está faltando.", "No Nomad file is missing."), "verde")
            return None
        if not atualizar_codigo and not faltas:
            self.escrever(T("Nada foi baixado.", "Nothing was downloaded."))
            return None

        raiz = destino.raiz
        protecao = self.s.protecao if destino.local else protecao_hd.estado_protecao(raiz)
        estava_protegido = protecao in ("ativa", "parcial")
        if estava_protegido:
            try:
                if not protecao_hd.remover_protecao(raiz, self.escrever):
                    self.escrever(T("Não foi possível liberar o HD para gravação. Nada foi alterado.",
                                    "Could not unlock the drive for writing. Nothing was changed."), "vermelho")
                    return None
            except protecao_hd.ErroProtecao as erro:
                self.escrever(T(f"Não foi possível liberar o HD: {erro}. Nada foi alterado.",
                                f"Could not unlock the drive: {erro}. Nothing was changed."), "vermelho")
                return None
        pasta_atualizacoes = raiz / "pcs" / self.s.pc.id / "atualizacoes"
        antigo = destino.manifesto.impressao_digital if destino.manifesto else "?"
        backup = novo = None
        resultado = reparo.Resultado()
        try:
            if atualizar_codigo:
                backup = atualizacao.aplicar(raiz, conteudo, pasta_atualizacoes, destino.versao)
            if faltas:
                resultado = reparo.recuperar(raiz, faltas, conteudo, itens_pasta, self.escrever,
                                             barra=lambda nome: terminal.BarraProgresso(nome[:30]))
            no_manifesto = {c for c in (destino.manifesto.arquivos if destino.manifesto else {})}
            precisa_assinar = atualizar_codigo or any(r.casefold() not in no_manifesto for r in resultado.recuperados)
            if precisa_assinar:
                barra = terminal.BarraProgresso(T("Reassinando", "Re-signing"))
                novo = integridade.gerar_manifesto(raiz, barra)
                barra.fim()
                # Assinatura do autor: a do pacote oficial (código novo) ou a que já existia (só baixou extras).
                # Só fica a que confere com o código que está no disco agora; senão, versão não oficial.
                novo = integridade.com_assinatura(novo, chave_publica.CHAVE_PUBLICA_PACOTES, (
                    aberto.assinatura_codigo if aberto.oficial else None,
                    destino.manifesto.assinatura if destino.manifesto else None))
                integridade.salvar_manifesto(raiz, novo)
        except (atualizacao.ErroAtualizacao, integridade.ErroIntegridade) as erro:
            self.escrever(str(erro), "vermelho")
            return None
        finally:
            if estava_protegido:
                try:
                    protecao_hd.aplicar_protecao(raiz, self.escrever,
                                                 permitir_disco_do_sistema=protecao_hd.esta_no_disco_do_sistema(raiz))
                except protecao_hd.ErroProtecao as erro:
                    self.escrever(T(f"⚠ Reaplique a proteção com /proteger: {erro}",
                                    f"⚠ Re-apply the protection with /proteger: {erro}"), "amarelo")
        if atualizar_codigo:
            atualizacao.registrar_historico(pasta_atualizacoes, {
                "de": plano.versao_atual, "para": plano.versao_nova, "oficial": aberto.oficial,
                "origem": "link oficial" if do_link_oficial else origem, "local": str(raiz),
                "impressao_digital": novo.impressao_digital if novo else None,
                "recuperados": resultado.recuperados})
            rotulo = "" if aberto.oficial else T(" (NÃO OFICIAL)", " (UNOFFICIAL)")
            self.escrever(T(f"✓ Nomad atualizado para a versão {plano.versao_nova}{rotulo}.",
                            f"✓ Nomad updated to version {plano.versao_nova}{rotulo}.")
                          + ("" if destino.local else f"  ({raiz})"), "verde")
            self.escrever(T("  Backup da versão anterior: ", "  Backup of the previous version: ") + str(backup))
        for rel in resultado.recuperados:
            self.escrever(T("  [✓] recuperado: ", "  [✓] recovered: ") + rel, "verde")
        for rel, motivo in resultado.falhas:
            self.escrever(T("  [✗] não recuperado: ", "  [✗] not recovered: ") + f"{rel} — {motivo}", "vermelho")
        if novo is not None:
            self.escrever(T("  Impressão digital antiga: ", "  Old fingerprint: ") + antigo)
            self.escrever(T("  Impressão digital NOVA:   ", "  NEW fingerprint:  ") + novo.impressao_digital
                          + T("  ← anote em outro lugar", "  ← write it down somewhere else"), "ciano")
        if destino.local and (atualizar_codigo or novo is not None):
            self.escrever(T("O Nomad vai fechar agora. Abra de novo para usar a versão nova.",
                            "Nomad will close now. Open it again to use the new version."), "amarelo")
            return SAIR
        if not destino.local:
            self.escrever(T("Este Nomad continua aberto; a cópia atualizada já pode ser usada.",
                            "This Nomad stays open; the updated copy is ready to use."), "cinza")
        return None


def executar_chat(sessao: Sessao, perguntar: Callable[[str], str] = input,
                  mostrar: Callable[[str], None] = print) -> int:
    from . import ponte
    return Chat(sessao, perguntar, mostrar, janela=ponte.atual()).executar()

