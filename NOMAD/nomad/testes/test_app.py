"""Testes da versão 8.0: o aplicativo (app.py), os dados do PC (dados_pc.py) e as cores da logo.

Os dados do PC rodam em qualquer sistema (com valores falsos). O aplicativo de verdade
precisa do CustomTkinter (vai junto em nomad/_libs, no Windows) e de uma tela: no GitHub
Actions (Windows) ele roda; sem eles, esses testes são pulados.
"""
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from nomad import NOME, VERSAO, dados_pc, edicoes, idioma, ponte, tema, terminal
from nomad.testes import test_banner_chat as tbc
from nomad.testes import test_janela as tj
from nomad.testes.test_janela import esperar


# ------------------------------------------------------------- dados do PC --
class PsutilFalso:
    """Imita o psutil com números conhecidos."""

    def __init__(self, falhar: bool = False):
        self.falhar = falhar

    def _talvez_falhar(self):
        if self.falhar:
            raise PermissionError("acesso negado")

    def cpu_percent(self, interval=None):
        self._talvez_falhar()
        return 12.0

    def cpu_count(self, logical=True):
        return 6

    def virtual_memory(self):
        self._talvez_falhar()
        gb = 1024 ** 3
        return SimpleNamespace(total=32 * gb, available=22 * gb)

    def boot_time(self):
        return time.time() - (3 * 3600 + 12 * 60 + 30)

    def net_if_stats(self):
        return {"Loopback Pseudo-Interface 1": SimpleNamespace(isup=True), "Wi-Fi": SimpleNamespace(isup=True)}

    def pids(self):
        self._talvez_falhar()
        return list(range(187))


class TestDadosPC(unittest.TestCase):
    def coletor(self, ps=None, gpu=(None, None, None, None), **kw):
        c = dados_pc.Coletor(ler_gpu=lambda: gpu, **kw)
        c.ps = ps if ps is not None else PsutilFalso()
        return c

    def test_le_tudo_com_o_psutil(self):
        d = self.coletor(gpu=("NVIDIA GeForce RTX 2060", 0.04, 0.6, 6.0)).coletar()
        self.assertAlmostEqual(d.cpu.fracao, 0.12)
        self.assertEqual(d.nucleos, 6)
        self.assertAlmostEqual(d.ram.usado, 10.0)
        self.assertAlmostEqual(d.ram.total, 32.0)
        self.assertAlmostEqual(d.ram.fracao, 10 / 32)
        self.assertEqual(d.processos, 187)
        self.assertTrue(d.rede)
        self.assertEqual(dados_pc.duracao(d.ligado_ha_s), "3 h 12 min")
        self.assertEqual((d.gpu_nome, d.gpu_uso, d.gpu.usado, d.gpu.total), ("NVIDIA GeForce RTX 2060", 0.04, 0.6, 6.0))
        self.assertIsNotNone(d.disco.total)              # o disco é lido sem psutil
        self.assertIsNotNone(d.sistema)

    def test_uma_leitura_que_falha_nao_derruba_as_outras(self):
        d = self.coletor(ps=PsutilFalso(falhar=True)).coletar()
        self.assertIsNone(d.cpu.fracao)
        self.assertIsNone(d.ram.total)
        self.assertIsNone(d.processos)
        self.assertTrue(d.rede)                          # essa não falhou
        self.assertIsNotNone(d.ligado_ha_s)

    def test_sem_psutil_tudo_fica_nao_detectado(self):
        c = self.coletor()
        c.ps = None
        d = c.coletar()
        self.assertIsNone(d.cpu.fracao)
        self.assertIsNone(d.processos)
        self.assertIsNone(d.rede)

    def test_placa_sem_nvidia_usa_o_nome_do_verificador(self):
        d = self.coletor(gpu_nome="AMD Radeon RX 6600", vram_gb=8.0).coletar()
        self.assertEqual(d.gpu_nome, "AMD Radeon RX 6600")
        self.assertIsNone(d.gpu_uso)
        self.assertEqual(d.gpu.total, 8.0)
        self.assertIsNone(d.gpu.fracao)                  # sem uso medido, a barra não inventa nada

    def test_nvidia_smi_lido_de_5_em_5_segundos(self):
        chamadas = []
        agora = [100.0]
        c = dados_pc.Coletor(ler_gpu=lambda: chamadas.append(1) or ("X", 0.5, 1.0, 6.0),
                             relogio=lambda: agora[0])
        c.ps = PsutilFalso()
        c.coletar()
        agora[0] += 2
        c.coletar()
        self.assertEqual(len(chamadas), 1)
        agora[0] += 4
        c.coletar()
        self.assertEqual(len(chamadas), 2)

    def test_interpretar_nvidia(self):
        self.assertEqual(dados_pc.interpretar_nvidia("NVIDIA GeForce RTX 2060, 4, 614, 6144\n"),
                         ("NVIDIA GeForce RTX 2060", 0.04, 614 / 1024, 6.0))
        self.assertEqual(dados_pc.interpretar_nvidia("lixo"), (None, None, None, None))
        nome, uso, usado, total = dados_pc.interpretar_nvidia("Placa, 900, -5, abc")
        self.assertEqual((nome, uso, usado, total), ("Placa", None, None, None))   # fora do esperado vira None

    def test_sem_nvidia_smi_nao_executa_nada(self):
        executou = []
        with mock.patch.object(dados_pc.shutil, "which", return_value=None):
            self.assertEqual(dados_pc.ler_nvidia(lambda *a, **k: executou.append(1)), (None, None, None, None))
        self.assertEqual(executou, [])

    def test_nvidia_smi_sem_janela_e_com_tempo_maximo(self):
        visto = {}

        def executar(cmd, **kw):
            visto.update(kw, cmd=cmd)
            return SimpleNamespace(returncode=0, stdout="RTX, 1, 2, 3\n")
        with mock.patch.object(dados_pc.shutil, "which", return_value="nvidia-smi"):
            dados_pc.ler_nvidia(executar)
        self.assertEqual(visto["timeout"], dados_pc.TEMPO_MAXIMO_NVIDIA_S)
        self.assertIn("--format=csv,noheader,nounits", visto["cmd"])
        self.assertNotIn("shell", visto)

    def test_nvidia_smi_travado_vira_nao_detectado(self):
        def executar(*a, **k):
            raise dados_pc.subprocess.TimeoutExpired("nvidia-smi", 3)
        with mock.patch.object(dados_pc.shutil, "which", return_value="nvidia-smi"):
            self.assertEqual(dados_pc.ler_nvidia(executar), (None, None, None, None))

    def test_textos(self):
        self.assertEqual(dados_pc.gb(9.84), "9,8 GB")
        self.assertEqual(dados_pc.gb(9.84, ingles=True), "9.8 GB")
        self.assertEqual(dados_pc.gb(312.4), "312 GB")
        self.assertEqual(dados_pc.gb(None), "—")
        self.assertEqual(dados_pc.duracao(None), "não detectado")
        self.assertEqual(dados_pc.duracao(59), "0 min")
        self.assertEqual(dados_pc.duracao(2 * 86400 + 4 * 3600), "2 dias 4 h")
        self.assertEqual(dados_pc.duracao(86400, ingles=True), "1 day 0 h")


# ------------------------------------------------------------ cores e versão --
class TestCoresDaLogo(unittest.TestCase):
    def test_edicao_nomad_em_azul(self):
        self.assertEqual(edicoes.POR_CODIGO["p"].cor, "azul")
        self.assertEqual(edicoes.POR_CODIGO["l"].cor, "verde")
        self.assertEqual(tema.COR_EDICAO["azul"], tema.AZUL)

    def test_azul_no_terminal_e_na_janela(self):
        antigo = terminal._ansi
        try:
            terminal.forcar_cores()
            texto = terminal.cor("Nomad", "azul")
        finally:
            terminal._ansi = antigo
        self.assertIn("\x1b[94m", texto)
        self.assertEqual(ponte.Interpretador().alimentar(texto + "\n"), [("linha", [("Nomad", ("azul",))])])

    def test_versao_8(self):
        self.assertEqual(VERSAO, "8.0")

    def test_recursos_da_logo(self):
        from nomad import app
        for nome in ("nomad.ico", "logo_36.png", "logo_256.png"):
            self.assertTrue((app.RECURSOS / nome).is_file(), nome)
        self.assertEqual((app.RECURSOS / "nomad.ico").read_bytes()[:4], b"\x00\x00\x01\x00")   # ícone do Windows


class TestEstadoParaOInicio(unittest.TestCase):
    """A tela Início recebe os dados do verificador e a quarentena, nunca o nome do modelo."""
    setUp = tbc.TestChat.setUp
    tearDown = tbc.TestChat.tearDown
    rodar = tj.TestChatNaJanela.rodar

    def test_estado_tem_os_dados_do_inicio(self):
        p = ponte.Ponte()
        self.rodar(p)
        self.assertTrue(esperar(lambda: p.esperando))
        e = p.estado()
        for chave in ("gpu_nome", "vram_gb", "ram_total_gb", "impressao", "quarentena"):
            self.assertIn(chave, e)
        self.assertIn(e["quarentena"], (0, None))
        self.assertNotIn("Qwen", repr(e))
        p.responder("/sair")
        self.assertTrue(p.aguardar_fim(5))


# --------------------------------------------------------- abrir o aplicativo --
class TestAbrir(unittest.TestCase):
    def test_sem_customtkinter_devolve_none(self):
        from nomad import app

        class SemCtk:
            def set_appearance_mode(self, _):
                raise ImportError("sem customtkinter")
        self.assertIsNone(app.abrir(lambda p, m: 0, ctk=SemCtk()))

    def test_inicio_tenta_o_app_depois_a_janela_antiga(self):
        """--janela: app.abrir; se devolver None, janela.abrir; --classica pula o app."""
        from nomad import inicio
        fonte = inicio.__file__
        from pathlib import Path
        texto = Path(fonte).read_text(encoding="utf-8")
        self.assertIn("from nomad import app", texto)
        self.assertLess(texto.index("app.abrir(fluxo)"), texto.index("janela.abrir(fluxo)"))
        self.assertIn('"--classica"', texto)


def _ctk_disponivel():
    try:
        import tkinter
        import customtkinter  # noqa: F401
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@unittest.skipUnless(_ctk_disponivel(), "sem CustomTkinter ou sem tela")
class TestAppDeVerdade(unittest.TestCase):
    def setUp(self):
        import customtkinter as ctk
        from nomad import app
        self.app_mod, self.ctk = app, ctk
        ctk.set_appearance_mode("dark")
        self.raiz = ctk.CTk()
        self.raiz.withdraw()
        self.p = ponte.Ponte()
        self.estado = {"edicao": "Nomad", "cor": "azul", "oficial": True, "idioma": "pt", "modo": "leigo",
                       "ia": "pronto", "gpu_nome": "NVIDIA GeForce RTX 2060", "vram_gb": 6.0, "quarentena": 3}
        self.p.fonte_estado = lambda: dict(self.estado)
        self.a = app.App(self.raiz, self.p, ctk)
        antigo = sys.stdout
        sys.stdout = ponte.Saida(self.p)
        self.addCleanup(lambda: setattr(sys, "stdout", antigo))
        _cores = terminal._ansi
        terminal.forcar_cores()
        self.addCleanup(lambda: setattr(terminal, "_ansi", _cores))

    def tearDown(self):
        self.a._parar_coleta.set()
        self.p.fechar()
        self.p.aguardar_fim(5)
        try:
            for pendente in self.raiz.tk.call("after", "info"):
                self.raiz.after_cancel(pendente)
            self.raiz.destroy()
        except Exception:  # noqa: BLE001
            pass
        idioma.definir("pt")
        self.a = self.raiz = self.p = None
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

    def iniciar_chat(self, antes=None):
        def fluxo(perguntar, mostrar):
            if antes:
                antes(perguntar, mostrar)
            while True:
                r = self.p.perguntar_chat("nomad> ")
                mostrar("eco: " + r)
        self.p.iniciar(fluxo)

    def test_abas_e_cartao_da_versao(self):
        self.assertEqual(tuple(self.a.nav), self.app_mod.ABAS)
        self.assertEqual(self.app_mod.ABAS[1], "conversa")         # a Conversa é a segunda aba
        self.assertEqual(self.a.lbl_versao.cget("text"), f"{NOME} {VERSAO}")
        self.assertIn("OFICIAL", self.a.lbl_oficial.cget("text"))
        self.assertEqual(self.a.aba_atual, "conversa")              # enquanto o Nomad abre

    def test_vai_para_o_inicio_quando_o_nomad_fica_pronto_e_mostra_os_dados(self):
        self.iniciar_chat()
        self.assertTrue(self.girar(lambda: self.a.aba_atual == "inicio"))
        self.a._dados = dados_pc.DadosPC(cpu=dados_pc.Uso(fracao=0.12), cpu_nome="AMD Ryzen 5 5600", nucleos=6,
                                         ram=dados_pc.Uso(10.0, 32.0, 10 / 32), processos=187, rede=True)
        self.girar(segundos=0.6)
        m = self.a.inicio.medidores
        self.assertEqual(m["cpu"].valor.cget("text"), "12%")
        self.assertIn("AMD Ryzen 5 5600 · 6 núcleos", m["cpu"].detalhe.cget("text"))
        self.assertEqual(m["ram"].valor.cget("text"), "10,0 GB")
        self.assertEqual(self.a.inicio.linhas["processos"][1].cget("text"), "187")
        self.assertEqual(self.a.inicio.linhas["quarentena"][1].cget("text"), "3")
        self.assertIn("OFICIAL", self.a.inicio.lbl_faixa.cget("text"))

    def test_nao_oficial_em_vermelho(self):
        self.estado["oficial"] = False
        self.iniciar_chat()
        self.assertTrue(self.girar(lambda: self.a.aba_atual == "inicio"))
        self.a._dados = dados_pc.DadosPC()
        self.girar(segundos=0.6)
        self.assertIn("NÃO", self.a.inicio.lbl_faixa.cget("text"))
        self.assertEqual(self.a.inicio.lbl_faixa.cget("text_color"), tema.VERMELHO)

    def test_pergunta_do_nomad_volta_para_a_conversa(self):
        def antes(perguntar, mostrar):
            self.p.perguntar_chat("nomad> ")
            perguntar("Deseja continuar? [S/N] ")
        self.iniciar_chat(antes)
        self.assertTrue(self.girar(lambda: self.a.aba_atual == "inicio"))
        self.a.mostrar("ajustes")
        self.p.responder("oi")
        self.assertTrue(self.girar(lambda: self.a.aba_atual == "conversa"))

    def test_botao_de_ajuste_digita_o_comando_na_conversa(self):
        self.iniciar_chat()
        self.assertTrue(self.girar(lambda: self.a.aba_atual == "inicio"))
        self.a.mostrar("ajustes")
        self.a._ajuste("idioma")
        self.assertEqual(self.a.aba_atual, "conversa")
        self.assertTrue(self.girar(lambda: "eco: /idioma en" in self.a.chat.texto.get("1.0", "end")))

    def test_comando_com_o_nomad_ocupado_nao_e_enviado(self):
        self.a.comando("/status")                 # o Nomad ainda nem perguntou nada
        self.assertEqual(self.a.aba_atual, "conversa")
        self.assertIn("Termine", self.a.chat.lbl_aviso.cget("text"))

    def test_idioma_troca_os_textos(self):
        self.estado["idioma"] = "en"
        idioma.definir("en")
        self.a.mostrar("ajustes")
        self.girar(segundos=0.6)
        self.assertEqual(self.a.nav["inicio"].cget("text").strip(), "Home")
        self.assertEqual(self.a.aba_atual, "ajustes")
        self.assertTrue(self.a.paginas["ajustes"].winfo_exists())
