"""A resposta da IA aparecendo enquanto ela escreve (Etapa B), com as mesmas limpezas de sempre."""
import time
import unittest
from contextlib import contextmanager

from nomad.cerebro import Cerebro, Transmissao
from nomad.llm import Resposta, resposta_parcial


class Tela:
    def __init__(self, interromper_em: str | None = None):
        self.linhas: list[str] = []
        self.parciais: list[str] = []
        self.interromper_em = interromper_em

    def escrever(self, texto="", cor=None):
        self.linhas.append(texto)

    def escrever_parcial(self, texto):
        self.parciais.append(texto)
        if self.interromper_em and self.interromper_em in texto:
            self.interromper_em = None
            raise KeyboardInterrupt          # como o botão Parar / Ctrl+C no meio da resposta

    def perguntar(self, _rotulo):
        return ""

    @contextmanager
    def aguardar(self, _rotulo):
        yield


class LLMQueEscreve:
    """Entrega a resposta em pedaços pelo ao_escrever, como o ClienteLLM com streaming."""

    def __init__(self, *respostas, pausa=0.01):
        self.respostas = list(respostas)
        self.abortos = 0
        self.pausa = pausa

    def conversar(self, mensagens, limite_pensamento=None, ao_escrever=None):
        texto = self.respostas.pop(0) if self.respostas else "fim"
        for i in range(1, len(texto) + 1):
            parcial = resposta_parcial(texto[:i])
            if ao_escrever and parcial:
                ao_escrever(parcial)
                time.sleep(self.pausa)           # a IA escreve aos poucos
        from nomad.llm import separar_pensamento
        pensamento, final = separar_pensamento(texto)
        return Resposta(final, pensamento, 10, 0.1)

    def abortar(self):
        self.abortos += 1


def cerebro(cliente) -> Cerebro:
    c = Cerebro(None, "normal", 8192, lambda: "leigo")
    c.cliente = cliente
    return c


class TestTransmissao(unittest.TestCase):
    def setUp(self):
        from nomad import terminal
        antes = terminal._ansi
        terminal._ansi = False                      # texto sem cores: mais fácil de comparar
        self.addCleanup(lambda: setattr(terminal, "_ansi", antes))
    def test_resposta_aparece_linha_por_linha_sem_repetir(self):
        tela = Tela()
        cerebro(LLMQueEscreve("Olá **mundo**\n\n| a | b |\n|---|---|\n| 1 | 2 |\nFim")).responder("oi", tela)
        self.assertEqual(tela.linhas, ["Olá mundo", "", "a — b", "1 — 2", "Fim"])
        self.assertTrue(any(p.startswith("Olá") and p != "Olá mundo" for p in tela.parciais),
                        tela.parciais)                     # a linha aparece enquanto é escrita
        self.assertEqual(tela.parciais[-1], "")             # e a linha provisória some no fim

    def test_raciocinio_nunca_aparece(self):
        tela = Tela()
        cerebro(LLMQueEscreve("<think>plano secreto</think>Resposta curta")).responder("oi", tela)
        self.assertEqual(tela.linhas, ["Resposta curta"])
        self.assertFalse(any("secreto" in t for t in tela.linhas + tela.parciais))

    def test_acao_nunca_aparece_e_texto_nao_repete(self):
        tela = Tela()
        resposta = 'Vou listar a pasta.\n<acao>{"ferramenta": "listar", "argumentos": {}}</acao>'
        cerebro(LLMQueEscreve(resposta, "Pronto.")).responder("liste", tela)
        tudo = tela.linhas + tela.parciais
        self.assertEqual(tela.linhas.count("Vou listar a pasta."), 1)
        self.assertFalse(any("<a" in t or "argumentos" in t for t in tudo))
        self.assertIn("Pronto.", tela.linhas)

    def test_parar_no_meio_deixa_o_que_ja_foi_escrito(self):
        tela = Tela(interromper_em="segunda")
        cl = LLMQueEscreve("primeira linha\nsegunda linha comprida")
        cerebro(cl).responder("oi", tela)
        self.assertEqual(tela.linhas[0], "primeira linha")
        self.assertTrue(tela.linhas[1].startswith("segunda"))
        self.assertNotEqual(tela.linhas[1], "segunda linha comprida")   # parou no meio
        self.assertEqual(tela.linhas[-1], "Interrompido.")
        self.assertEqual(cl.abortos, 1)

    def test_sem_streaming_continua_como_antes(self):
        class Antigo:
            def conversar(self, mensagens, limite_pensamento=None):
                return Resposta("Resposta inteira", "", 3, 0.1)

            def abortar(self):
                pass
        tela = Tela()
        cerebro(Antigo()).responder("oi", tela)
        self.assertEqual(tela.linhas, ["Resposta inteira"])
        self.assertEqual(tela.parciais, [])

    def test_prefixo_de_acao_fica_guardado(self):
        tela = Tela()
        t = Transmissao(tela)
        t.receber("Texto <ac")
        self.assertEqual(tela.parciais[-1], "Texto ")
        t.receber("Texto <acao>{")
        self.assertFalse(any("<" in p for p in tela.parciais))

    def test_emojis_e_controles_saem(self):
        tela = Tela()
        cerebro(LLMQueEscreve("Pronto \U0001F600\nSem \x1b[2Jcontrole")).responder("oi", tela)
        self.assertEqual(tela.linhas[0], "Pronto")
        self.assertNotIn("\x1b[2J", tela.linhas[1])


if __name__ == "__main__":
    unittest.main()
