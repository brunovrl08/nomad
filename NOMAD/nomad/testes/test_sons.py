"""Sons de aviso do Windows: quando tocam, quando não tocam e o comando /som (rodam em qualquer sistema)."""
import time
import unittest

from nomad import preferencias, sons
from nomad.main import Chat
from nomad.testes import test_banner_chat as tbc


class TocadorFalso:
    def __init__(self, existentes=None, erro=False):
        self.tocados: list[str] = []
        self.existentes = existentes
        self.erro = erro

    def __call__(self, apelido):
        if self.erro:
            raise OSError("placa de som sumiu")
        self.tocados.append(apelido)
        return self.existentes is None or apelido in self.existentes


class Base(unittest.TestCase):
    def setUp(self):
        self.antes = (sons._tocador, sons.ligado(), sons.DURACAO_MINIMA_FIM)
        self.tocador = TocadorFalso()
        sons._tocador = self.tocador

    def tearDown(self):
        sons._tocador, ligado, sons.DURACAO_MINIMA_FIM = self.antes
        sons.ligar(ligado)


class TestSons(Base):
    def test_desligado_nao_toca(self):
        sons.ligar(False)
        sons.tocar("pergunta")
        self.assertEqual(self.tocador.tocados, [])

    def test_toca_o_som_do_windows(self):
        sons.ligar(True)
        sons.tocar("pergunta")
        sons.tocar("fim")
        self.assertEqual(self.tocador.tocados, ["SystemExclamation", "Notification.Default"])

    def test_se_o_som_nao_existe_tenta_o_proximo(self):
        sons._tocador = t = TocadorFalso(existentes={"SystemAsterisk"})
        sons.ligar(True)
        sons.tocar("fim")
        self.assertEqual(t.tocados, ["Notification.Default", "SystemAsterisk"])

    def test_erro_no_som_nunca_derruba(self):
        sons._tocador = TocadorFalso(erro=True)
        sons.ligar(True)
        sons.tocar("fim")                  # não lança nada
        sons.tocar("desconhecido")


class TestSonsNoChat(Base):
    conversar = tbc.TestChat.conversar          # reaproveita o chat de teste (sessão falsa, motor parado)

    def setUp(self):
        tbc.TestChat.setUp(self)
        Base.setUp(self)
        sons.ligar(True)

    def tearDown(self):
        Base.tearDown(self)
        tbc.TestChat.tearDown(self)

    def chat(self, ler):
        return Chat(self.sessao, ler, lambda _t: None, limpar_tela=False)

    def test_pergunta_toca_som_de_atencao(self):
        c = self.chat(lambda _p: "sim")
        self.assertEqual(c.perguntar("Confirma? "), "sim")
        self.assertEqual(self.tocador.tocados, ["SystemExclamation"])

    def test_tarefa_longa_toca_som_de_fim(self):
        sons.DURACAO_MINIMA_FIM = 0.05
        c = self.chat(lambda _p: "")
        c._tarefa(time.sleep, 0.1)
        self.assertEqual(self.tocador.tocados, ["Notification.Default"])

    def test_tarefa_rapida_nao_toca(self):
        c = self.chat(lambda _p: "")
        c._tarefa(lambda: None)
        self.assertEqual(self.tocador.tocados, [])

    def test_espera_pelo_usuario_nao_conta_como_trabalho(self):
        sons.DURACAO_MINIMA_FIM = 0.2

        def ler_devagar(_p):
            time.sleep(0.3)                # o usuário demorou para responder
            return "n"
        c = self.chat(ler_devagar)
        c._tarefa(c.perguntar, "Confirma? ")
        self.assertEqual(self.tocador.tocados, ["SystemExclamation"])     # só o de atenção, não o de fim

    def test_prompt_principal_nao_toca(self):
        sons.DURACAO_MINIMA_FIM = 999
        self.conversar("/sair")
        self.assertEqual(self.tocador.tocados, [])

    def test_comando_som_liga_desliga_e_salva(self):
        sons.DURACAO_MINIMA_FIM = 999
        _, _, texto = self.conversar("/som desligar", "/sair")
        self.assertFalse(sons.ligado())
        self.assertIn("DESLIGADOS", texto)
        self.assertEqual(preferencias.ler(self.sessao.pc.pasta, "som"), "desligado")
        _, _, texto = self.conversar("/som", "/sair")
        self.assertTrue(sons.ligado())
        self.assertEqual(preferencias.ler(self.sessao.pc.pasta, "som"), "ligado")

    def test_aparece_na_ajuda(self):
        _, _, texto = self.conversar("/ajuda", "/sair")
        self.assertIn("/som", texto)


if __name__ == "__main__":
    unittest.main()
