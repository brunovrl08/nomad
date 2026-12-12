"""Testes da Etapa B: ponte entre o núcleo e a janela, e a janela gráfica (Tkinter).

A ponte roda em qualquer sistema. Os testes da janela de verdade precisam do
Tkinter e de uma tela: no GitHub Actions (Windows) eles rodam; sem tela, são pulados.
"""
import io
import shutil
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock
from pathlib import Path

from nomad import NOME, VERSAO, idioma, ponte, terminal
from nomad.main import Chat
from nomad.testes import test_banner_chat as tbc


def esperar(condicao, segundos=5.0):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicao():
            return True
        time.sleep(0.01)
    return False


def eventos(p: ponte.Ponte) -> list:
    saida = []
    while not p.eventos.empty():
        saida.append(p.eventos.get_nowait())
    return saida


def texto_de(evs) -> str:
    partes = []
    for ev in evs:
        if ev[0] in ("linha", "viva"):
            partes.append("".join(t for t, _ in ev[1]))
        elif ev[0] == "pergunta":
            partes.append("".join(t for t, _ in ev[1]))
    return "\n".join(partes)


class TestInterpretador(unittest.TestCase):
    def test_cores_e_estilos(self):
        i = ponte.Interpretador()
        evs = i.alimentar("a \x1b[91mvermelho\x1b[0m \x1b[1;93mforte\x1b[0m\n")
        self.assertEqual(evs[-1], ("linha", [("a ", ()), ("vermelho", ("vermelho",)), (" ", ()),
                                             ("forte", ("negrito", "amarelo"))]))

    def test_linha_viva_do_indicador(self):
        i = ponte.Interpretador()
        self.assertEqual(i.alimentar("\r⠋ pensando... 1 s")[-1], ("viva", [("⠋ pensando... 1 s", ())]))
        self.assertEqual(i.alimentar("\r⠙ pensando... 2 s")[-1], ("viva", [("⠙ pensando... 2 s", ())]))
        self.assertEqual(i.alimentar("\r\x1b[2K")[-1], ("viva", []))           # o indicador some
        self.assertEqual(i.alimentar("pronto\n"), [("linha", [("pronto", ())])])

    def test_limpar_tela(self):
        i = ponte.Interpretador()
        self.assertIn(("limpar",), i.alimentar("\x1b[2J\x1b[3J\x1b[H"))

    def test_sem_ansi(self):
        self.assertEqual(ponte.sem_ansi("\x1b[96mnomad-P> \x1b[0m"), "nomad-P> ")


class TestClassificar(unittest.TestCase):
    def tearDown(self):
        idioma.definir("pt")

    def test_confirmacoes_fortes_sao_digitadas(self):
        for rotulo in ("Para continuar, o dono do computador deve digitar CONCORDO: ",
                       "Para atualizar, digite ATUALIZAR: ", "To update, type UPDATE: ",
                       "Para confirmar, digite APAGAR LOGS: ", "Para aceitar o risco, digite NAO OFICIAL: ",
                       "Ação em massa: digite o número de itens (37) para confirmar: ",
                       "Para assinar, digite ASSINAR (em maiúsculas): "):
            with self.subTest(rotulo=rotulo):
                p = ponte.classificar(rotulo)
                self.assertEqual(p.tipo, "digitado")
                self.assertEqual(p.botoes, ())          # nunca um botão
                self.assertTrue(p.espera_voce)

    def test_sim_nao(self):
        p = ponte.classificar("Continuar? [S/N] ")
        self.assertEqual([(b.rotulo, b.resposta) for b in p.botoes], [("Sim", "s"), ("Não", "n")])
        idioma.definir("en")
        p = ponte.classificar("Continue? [Y/N] ")
        self.assertEqual([(b.rotulo, b.resposta) for b in p.botoes], [("Yes", "s"), ("No", "n")])
        self.assertTrue(idioma.sim("s"))

    def test_digite_sim_vira_botao(self):
        p = ponte.classificar('Digite "sim" para confirmar: ')
        self.assertEqual([b.resposta for b in p.botoes], ["sim", "não"])

    def test_menu_de_edicoes(self):
        p = ponte.classificar("Escolha (Enter = 1): ")
        nomes = [b.rotulo for b in p.botoes]
        self.assertEqual(nomes, ["Nomad", "nomad-L", "nomad-0"])
        self.assertIn("nomad-0", nomes)
        self.assertEqual(p.botoes[0].resposta, "1")
        self.assertNotIn("i", [b.resposta for b in p.botoes])    # o idioma não fica no menu de edições

    def test_opcoes_entre_colchetes(self):
        p = ponte.classificar("[1] Exportar  [2] Apagar  (Enter cancela): ")
        self.assertEqual([(b.rotulo, b.resposta) for b in p.botoes],
                         [("Exportar", "1"), ("Apagar", "2"), ("Cancelar", "")])
        p = ponte.classificar("[S] Sim, todas  [E] Escolher uma por uma  [D] Ver detalhes  [N] Não: ")
        self.assertEqual([b.resposta for b in p.botoes], ["s", "e", "d", "n"])

    def test_chat_e_texto_livre(self):
        self.assertEqual(ponte.classificar("nomad-P> ", "chat").tipo, "chat")
        self.assertFalse(ponte.classificar("nomad-P> ", "chat").espera_voce)
        p = ponte.classificar("Número para desfazer, P<n> para desfazer o pedido inteiro, Enter para sair: ")
        self.assertEqual(p.tipo, "texto")
        self.assertTrue(p.espera_voce)


class TestPonte(unittest.TestCase):
    def test_pergunta_e_resposta(self):
        p = ponte.Ponte()
        p.iniciar(lambda perguntar, mostrar: 0 if perguntar("Continuar? [S/N] ") == "s" else 1)
        self.assertTrue(esperar(lambda: p.esperando))
        self.assertFalse(p.ocupado)
        self.assertTrue(p.responder("s"))
        self.assertTrue(p.aguardar_fim(5))
        self.assertEqual(p.codigo_saida, 0)
        evs = eventos(p)
        self.assertEqual(evs[0][0], "pergunta")
        self.assertEqual(evs[0][2].tipo, "sim_nao")
        self.assertIn(("respondida",), evs)
        self.assertEqual(evs[-1], ("terminou", 0))
        self.assertFalse(p.responder("x"))                # ninguém perguntando: ignorado

    def test_fechar_vira_fim_da_entrada(self):
        p = ponte.Ponte()
        visto = []

        def fluxo(perguntar, _m):
            try:
                perguntar("nomad-P> ", )
            except EOFError:
                visto.append("eof")
            return 0
        p.iniciar(fluxo)
        self.assertTrue(esperar(lambda: p.esperando))
        p.fechar()
        self.assertTrue(p.aguardar_fim(5))
        self.assertEqual(visto, ["eof"])

    def test_parar_interrompe_so_quando_ocupado(self):
        p = ponte.Ponte()
        interrompido = threading.Event()

        def fluxo(perguntar, _m):
            perguntar("nomad-P> ")
            try:
                while True:                          # "trabalhando"
                    time.sleep(0.01)
            except KeyboardInterrupt:
                interrompido.set()
            return 0
        p.iniciar(fluxo)
        self.assertTrue(esperar(lambda: p.esperando))
        self.assertFalse(p.parar())                  # esperando o usuário: não há o que parar
        p.responder("oi")
        self.assertTrue(esperar(lambda: p.ocupado))
        self.assertTrue(p.parar())
        self.assertTrue(interrompido.wait(5))
        self.assertTrue(p.aguardar_fim(5))

    def test_sugerir_botoes_e_seletor_so_para_a_proxima_pergunta(self):
        p = ponte.Ponte()
        respostas = []

        def fluxo(perguntar, _m):
            ponte.sugerir([("Item 1", "1"), ("Sair", "")])
            respostas.append(perguntar("Número para desfazer: "))
            ponte.sugerir(seletor="arquivo")
            respostas.append(perguntar("Caminho do arquivo: "))
            respostas.append(perguntar("Outra coisa: "))
            return 0
        p.iniciar(fluxo)
        vistas = []
        for resposta in ("1", "C:\\x.nomad", "y"):
            self.assertTrue(esperar(lambda: p.esperando))
            vistas.append(next(ev[2] for ev in eventos(p) if ev[0] == "pergunta"))
            p.responder(resposta)
            esperar(lambda: not p.esperando, 1)
        self.assertTrue(p.aguardar_fim(5))
        self.assertEqual([(b.rotulo, b.resposta) for b in vistas[0].botoes], [("Item 1", "1"), ("Sair", "")])
        self.assertEqual((vistas[1].seletor, vistas[2].seletor, vistas[2].botoes), ("arquivo", None, ()))
        self.assertIsNone(ponte.atual())                          # a ponte sai de cena quando o Nomad termina

    def test_sugerir_fora_da_janela_nao_faz_nada(self):
        ponte.sugerir([("x", "1")])                               # terminal: nenhum erro, nada muda

    def test_saida_substitui_o_console(self):
        p = ponte.Ponte()
        s = ponte.Saida(p)
        self.assertTrue(s.isatty())
        with redirect_stdout(s):
            print("olá", "\x1b[92mverde\x1b[0m")
        self.assertEqual(eventos(p)[-1], ("linha", [("olá ", ()), ("verde", ("verde",))]))
        with self.assertRaises(OSError):
            s.fileno()

    def test_barra_de_progresso_vai_para_a_janela(self):
        p = ponte.Ponte()
        terminal.observador_progresso = p.progresso
        try:
            barra = terminal.BarraProgresso("Verificando o Nomad")
            barra(5, 10)
            barra.fim()
        finally:
            terminal.observador_progresso = None
        self.assertEqual(eventos(p), [("progresso", "Verificando o Nomad", 0.5),
                                      ("progresso", "Verificando o Nomad", 1.0),
                                      ("progresso", "Verificando o Nomad", None)])


class TestChatNaJanela(unittest.TestCase):
    """O chat de verdade (mesmo núcleo do terminal) rodando pela ponte."""
    setUp = tbc.TestChat.setUp
    tearDown = tbc.TestChat.tearDown

    def rodar(self, p: ponte.Ponte):
        def fluxo(perguntar, mostrar):
            return Chat(self.sessao, perguntar, mostrar, limpar_tela=False, fabrica_motor=tbc.MotorParado,
                        janela=p).executar()
        saida = ponte.Saida(p)
        antigo = sys.stdout
        sys.stdout = saida                       # como na janela (pythonw não tem console)
        _cores = terminal._ansi
        terminal.forcar_cores()
        self.addCleanup(lambda: setattr(terminal, "_ansi", _cores))
        self.addCleanup(lambda: setattr(sys, "stdout", antigo))
        p.iniciar(fluxo)

    def responder(self, p, texto):
        self.assertTrue(esperar(lambda: p.esperando), "o Nomad não perguntou nada")
        self.assertTrue(p.responder(texto))
        esperar(lambda: not p.esperando, 1)

    def test_status_sair_e_barra_de_cima(self):
        p = ponte.Ponte()
        self.rodar(p)
        self.assertTrue(esperar(lambda: p.esperando))
        e = p.estado()
        self.assertEqual((e["edicao"], e["cor"], e["idioma"], e["nome"], e["versao"]),
                         ("Nomad", "ciano", "pt", NOME, VERSAO))
        self.assertFalse(e["oficial"])                   # manifesto de teste, sem assinatura do GitHub
        self.assertNotIn("Qwen", repr(e))                # nunca o nome do modelo
        self.responder(p, "/status")
        self.responder(p, "/sair")
        self.assertTrue(p.aguardar_fim(5))
        self.assertTrue(p.fechar_ao_terminar)
        texto = texto_de(eventos(p))
        self.assertIn("INTEGRIDADE", texto)
        self.assertIn(f"{NOME} {VERSAO} · NÃO OFICIAL", texto)
        self.assertNotIn("Qwen", texto)

    def test_parar_interrompe_a_tarefa_e_o_chat_continua(self):
        comecou = threading.Event()

        def demorado(_self, _args):
            comecou.set()
            while True:
                time.sleep(0.01)
        original = Chat.cmd_status
        Chat.cmd_status = demorado
        self.addCleanup(lambda: setattr(Chat, "cmd_status", original))
        p = ponte.Ponte()
        self.rodar(p)
        self.responder(p, "/status")
        self.assertTrue(comecou.wait(5))
        self.assertTrue(esperar(lambda: p.ocupado))
        self.assertTrue(p.parar())
        self.assertTrue(esperar(lambda: p.esperando))   # voltou ao prompt: o Nomad continua aberto
        self.responder(p, "/sair")
        self.assertTrue(p.aguardar_fim(5))
        texto = texto_de(eventos(p))
        self.assertTrue("Cancelado." in texto or "Interrompido." in texto, texto[-300:])

    def test_fechar_a_janela_encerra_e_desliga_o_motor(self):
        p = ponte.Ponte()
        self.rodar(p)
        self.assertTrue(esperar(lambda: p.esperando))
        p.fechar()
        self.assertTrue(p.aguardar_fim(5))
        self.assertEqual(p.codigo_saida, 0)
        self.assertFalse(p.fechar_ao_terminar)


def _tk_disponivel() -> bool:
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@unittest.skipUnless(_tk_disponivel(), "sem Tkinter ou sem tela")
class TestJanelaDeVerdade(unittest.TestCase):
    def setUp(self):
        import tkinter
        from nomad import janela
        self.janela_mod = janela
        self.raiz = tkinter.Tk()
        self.raiz.withdraw()
        self.p = ponte.Ponte()
        self.j = janela.Janela(self.raiz, self.p)
        _cores = terminal._ansi
        terminal.forcar_cores()
        self.addCleanup(lambda: setattr(terminal, "_ansi", _cores))
        antigo = sys.stdout
        sys.stdout = ponte.Saida(self.p)                 # como na janela de verdade
        self.addCleanup(lambda: setattr(sys, "stdout", antigo))

    def tearDown(self):
        self.p.fechar()
        self.p.aguardar_fim(5)
        try:
            self.raiz.destroy()
        except Exception:  # noqa: BLE001
            pass
        idioma.definir("pt")
        # Os objetos do Tk só podem ser apagados na tarefa principal: solta tudo e recolhe AQUI.
        # (Se o coletor de lixo os apagasse depois, numa tarefa de outro teste, o Tcl derrubaria o Python.)
        self.j = self.raiz = self.p = None
        import gc
        gc.collect()

    def girar(self, condicao=lambda: False, segundos=3.0):
        limite = time.monotonic() + segundos
        while time.monotonic() < limite:
            self.raiz.update()
            if condicao():
                return True
            time.sleep(0.01)
        return False

    def conteudo(self) -> str:
        return self.j.texto.get("1.0", "end")

    def test_pergunta_com_botoes_alerta_amarelo_e_clique(self):
        respostas = []

        def fluxo(perguntar, _m):
            print("\x1b[91mAMEAÇA\x1b[0m encontrada")
            respostas.append(perguntar("Continuar? [S/N] "))
            return 0
        self.p.iniciar(fluxo)
        self.assertTrue(self.girar(lambda: self.j.pergunta is not None))
        self.assertIn("AMEAÇA encontrada", self.conteudo())
        self.assertIn("vermelho", self.j.texto.tag_names("1.0"))
        botoes = self.j.botoes.winfo_children()
        self.assertEqual([b.cget("text") for b in botoes], ["Sim", "Não"])
        self.girar(segundos=0.5)                          # depois de piscar, fica amarela
        self.assertEqual(self.j.area.cget("highlightbackground"), self.janela_mod.CORES["amarelo"])
        self.assertIn("espera", self.j.lbl_aviso.cget("text"))
        botoes[0].invoke()
        self.assertTrue(self.girar(lambda: not self.p.rodando))
        self.assertEqual(respostas, ["s"])
        self.assertIn("Continuar? [S/N] Sim", self.conteudo())
        self.assertEqual(self.j.area.cget("highlightbackground"), self.janela_mod.FUNDO)

    def test_confirmacao_forte_so_digitando(self):
        respostas = []
        self.p.iniciar(lambda perguntar, _m: respostas.append(perguntar("Para atualizar, digite ATUALIZAR: ")) or 0)
        self.assertTrue(self.girar(lambda: self.j.pergunta is not None))
        self.assertEqual(self.j.botoes.winfo_children(), [])
        self.j.entrada.insert(0, "ATUALIZAR")
        self.j.enviar()
        self.assertTrue(self.girar(lambda: not self.p.rodando))
        self.assertEqual(respostas, ["ATUALIZAR"])

    def test_barra_de_cima_so_edicao_oficial_idioma_versao(self):
        self.p.fonte_estado = lambda: {"edicao": "nomad-L", "cor": "verde", "oficial": True, "idioma": "pt",
                                       "modo": "leigo", "ia": "carregando"}
        self.j.atualizar_estado()
        topo = [self.j.lbl_edicao.cget("text"), self.j.lbl_oficial.cget("text"), self.j.lbl_idioma.cget("text"),
                self.j.lbl_versao.cget("text")]
        self.assertEqual(topo, ["nomad-L", "OFICIAL", "PT", f"{NOME} {VERSAO}"])
        self.assertEqual(self.raiz.title(), f"{NOME} {VERSAO} · OFICIAL")
        self.assertEqual(self.j.lbl_ia.cget("text"), "IA carregando...")
        self.p.fonte_estado = lambda: {"edicao": "nomad-P", "cor": "ciano", "oficial": False, "idioma": "en",
                                       "modo": "leigo", "ia": "pronto"}
        idioma.definir("en")
        self.j.atualizar_estado()
        self.assertEqual(self.j.lbl_oficial.cget("text"), "UNOFFICIAL")
        self.assertEqual(self.j.lbl_idioma.cget("text"), "EN")
        self.assertEqual(self.j.lbl_ia.cget("text"), "")             # IA pronta: nada a avisar

    def test_botoes_de_comando_e_parar(self):
        recebidos = []
        parado = threading.Event()

        def fluxo(perguntar, _m):
            recebidos.append(perguntar("nomad-P> ", "chat"))
            try:
                while True:
                    time.sleep(0.01)
            except KeyboardInterrupt:
                parado.set()
            return 0
        self.p.iniciar(fluxo)
        self.assertTrue(self.girar(lambda: self.j.pergunta is not None))
        self.assertEqual(self.j.area.cget("highlightbackground"), self.janela_mod.FUNDO)   # prompt do chat: sem alerta
        self.assertEqual(self.j.btn_comandos["status"].cget("state"), "normal")
        self.j.btn_comandos["status"].invoke()
        self.assertEqual(self.j.btn_parar.cget("text"), "Parar")       # o texto nunca some
        self.assertTrue(self.girar(lambda: self.p.ocupado
                                   and self.j.btn_parar.cget("fg") == self.janela_mod.CORES["vermelho"]))
        self.assertEqual(recebidos, ["/status"])
        self.assertEqual(self.j.btn_comandos["status"].cget("state"), "disabled")
        self.j.btn_parar.invoke()
        self.assertTrue(parado.wait(5))

    def test_progresso_e_linha_viva(self):
        def fluxo(_p, _m):
            barra = terminal.BarraProgresso("Verificando o Nomad")
            barra(1, 4)
            sys.stdout.write("\r⠋ pensando... 1 s")
            time.sleep(0.3)
            return 0
        terminal.observador_progresso = self.p.progresso
        try:
            self.p.iniciar(fluxo)
            self.assertTrue(self.girar(lambda: self.j.quadro_progresso.winfo_manager() == "pack"
                                       and "pensando" in self.conteudo()))
            self.assertEqual(self.j.lbl_progresso.cget("text"), "Verificando o Nomad")
            self.assertEqual(int(self.j.barra["value"]), 250)
        finally:
            terminal.observador_progresso = None
        self.assertTrue(self.girar(lambda: not self.p.rodando))

    def test_menu_mais_tem_os_outros_comandos(self):
        recebidos = []
        self.p.iniciar(lambda perguntar, _m: recebidos.append(perguntar("nomad> ", "chat")) or 0)
        self.assertTrue(self.girar(lambda: self.j.pergunta is not None))
        rotulos = [self.j.menu_mais.entrycget(i, "label") for i in range(self.j.menu_mais.index("end") + 1)]
        self.assertIn("Baixar a IA", rotulos)
        self.assertIn("Quarentena", rotulos)
        self.j.menu_mais.invoke(rotulos.index("Histórico de ações"))
        self.assertTrue(self.girar(lambda: not self.p.rodando))
        self.assertEqual(recebidos, ["/historico"])

    def test_seletor_de_arquivo(self):
        recebidos = []

        def fluxo(perguntar, _m):
            ponte.sugerir(seletor="arquivo")
            recebidos.append(perguntar("Caminho do arquivo: "))
            return 0
        self.p.iniciar(fluxo)
        self.assertTrue(self.girar(lambda: self.j.pergunta is not None))
        botoes = self.j.botoes.winfo_children()
        self.assertEqual(botoes[0].cget("text"), "Escolher arquivo...")
        with mock.patch("tkinter.filedialog.askopenfilename", return_value="/tmp/NOMAD_9.9.nomad"):
            botoes[0].invoke()
        self.assertTrue(self.girar(lambda: not self.p.rodando))
        self.assertEqual(recebidos, [str(Path("/tmp/NOMAD_9.9.nomad"))])

    def test_fim_mostra_aviso_e_desliga_a_entrada(self):
        self.p.iniciar(lambda _p, _m: 1)
        self.assertTrue(self.girar(lambda: self.j._terminou))
        self.assertIn("O Nomad foi encerrado", self.conteudo())
        self.assertEqual(self.j.entrada.cget("state"), "disabled")


if __name__ == "__main__":
    unittest.main()
