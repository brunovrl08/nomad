"""Testes do motor e do cliente HTTP, com um motor FALSO (servidor local) — rodam em qualquer sistema."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nomad.llm import ClienteLLM, ErroLLM
from nomad.motor import Motor, nova_chave

FALSO = str(Path(__file__).with_name("motor_falso.py"))


class TestMotorFalso(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(tempfile.mkdtemp(prefix="nomad_motor_"))
        self.motores = []

    def tearDown(self):
        for m in self.motores:
            m.parar()
        shutil.rmtree(self.pasta, ignore_errors=True)

    def motor(self, respostas=(), falhar=False):
        ambiente = {"NOMAD_TESTE_RESPOSTAS": json.dumps(list(respostas)), "NOMAD_TESTE_FALHAR": "1" if falhar else "0"}
        with mock.patch.dict(os.environ, ambiente):
            m = Motor(self.pasta, "motor/koboldcpp.exe", "modelo/x.gguf", 4096, "cuda", self.pasta / "logs",
                      comando_teste=[sys.executable, "-I", FALSO])
            self.motores.append(m)
            m.iniciar()
            m.esperar(30)
        return m

    def test_liga_responde_e_desliga(self):
        m = self.motor(["<think>pensei</think>Olá!"])
        self.assertEqual(m.estado.situacao, "pronto", m.estado.detalhe)
        r = m.cliente.conversar([{"role": "user", "content": "oi"}])
        self.assertEqual((r.texto, r.pensamento), ("Olá!", "pensei"))
        self.assertTrue(m.cliente.base.startswith("http://127.0.0.1:"))
        m.parar()
        self.assertEqual(m.estado.situacao, "parado")
        self.assertRaises(ErroLLM, m.cliente.conversar, [{"role": "user", "content": "oi"}])

    def test_chave_errada_e_recusada(self):
        m = self.motor()
        intruso = ClienteLLM(int(m.cliente.base.rsplit(":", 1)[1]), "chave-errada")
        with self.assertRaises(ErroLLM) as ctx:
            intruso.conversar([{"role": "user", "content": "oi"}])
        self.assertIn("401", str(ctx.exception))

    def test_mede_velocidade(self):
        m = self.motor()
        self.assertGreater(m.medir_velocidade(), 0)

    def test_motor_que_fecha_sozinho(self):
        m = self.motor(falhar=True)
        self.assertEqual(m.estado.situacao, "falhou")
        self.assertIn("fechou sozinho", m.estado.detalhe)
        self.assertTrue((self.pasta / "logs" / "motor.log").exists())

    def test_sem_arquivos_reais(self):
        m = Motor(self.pasta, "motor/koboldcpp.exe", "modelo/x.gguf", 4096, "cuda", self.pasta / "logs")
        m.iniciar()
        m.esperar(10)
        self.assertEqual(m.estado.situacao, "falhou")
        self.assertIn("não encontrado", m.estado.detalhe)

    def test_executavel_adulterado_nao_liga(self):
        for rel in ("motor/koboldcpp.exe", "modelo/x.gguf"):
            (self.pasta / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.pasta / rel).write_bytes(b"x")
        m = Motor(self.pasta, "motor/koboldcpp.exe", "modelo/x.gguf", 4096, "cuda", self.pasta / "logs",
                  verificar_executavel=lambda _rel: False)
        m.iniciar()
        m.esperar(10)
        self.assertIn("não confere com o manifesto", m.estado.detalhe)

    def test_chave_nunca_parece_uma_opcao(self):
        # Antes, 1 em cada 64 chaves começava com "-" e o motor não ligava (o teste acima falhava às vezes).
        chaves = {nova_chave() for _ in range(3000)}
        self.assertEqual(len(chaves), 3000)
        self.assertTrue(all(c.isalnum() and len(c) == 48 for c in chaves))

    def test_comando_real_tem_as_protecoes(self):
        m = Motor(self.pasta, "motor/koboldcpp.exe", "modelo/x.gguf", 8192, "cuda", self.pasta / "logs")
        cmd = m._comando(5555, "segredo")
        for esperado in ("--host", "127.0.0.1", "--password", "segredo", "--usecuda", "--contextsize", "8192",
                         "--flashattention", "--quantkv"):
            self.assertIn(esperado, cmd)
        self.assertNotIn("0.0.0.0", cmd)
        cmd_antigo = Motor(self.pasta, "motor/k.exe", "modelo/x.gguf", 4096, "pc_antigo", self.pasta)._comando(1, "k")
        self.assertNotIn("--usecuda", cmd_antigo)


class TestChatComIA(unittest.TestCase):
    """Do teclado à resposta, passando pelo motor falso de verdade (HTTP local)."""

    def test_conversa_de_ponta_a_ponta(self):
        from nomad.testes.test_banner_chat import TestChat
        caso = TestChat("test_status")
        caso.setUp()
        try:
            ambiente = {"NOMAD_TESTE_RESPOSTAS": json.dumps(["ok", "<think>hum</think>Oi, Bruno!"])}
            with mock.patch.dict(os.environ, ambiente):
                def fabrica(e):
                    return Motor(caso.raiz, e.motor, e.modelo_geral.arquivo, 4096, "cuda", caso.raiz / "logs",
                                 comando_teste=[sys.executable, "-I", FALSO])

                from nomad.main import Chat
                saida, entradas = [], ["olá", "/status", "/sair"]
                chat = Chat(caso.sessao, lambda _p: entradas.pop(0), saida.append, limpar_tela=False,
                            fabrica_motor=fabrica)
                chat.executar()
            texto = "\n".join(saida)
            self.assertIn("Oi, Bruno!", texto)
            self.assertNotIn("hum", texto)
            self.assertIn("tokens/s", texto)
            self.assertEqual(caso.sessao.motor.estado.situacao, "parado")       # desligado no /sair
        finally:
            caso.tearDown()


class TestStreaming(unittest.TestCase):
    """Cliente recebendo a resposta aos poucos (SSE), como o KoboldCpp faz com stream=true."""

    def servidor(self, pedacos, json_comum=None):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        caso = self
        caso.abortos = 0

        class M(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path == "/api/extra/abort":
                    caso.abortos += 1
                    corpo = b"{}"
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(corpo)))
                    self.end_headers()
                    self.wfile.write(corpo)
                    return
                if json_comum is not None:
                    corpo = json.dumps(json_comum).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(corpo)))
                    self.end_headers()
                    self.wfile.write(corpo)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                try:
                    for p in pedacos:
                        self.wfile.write(b"data: " + json.dumps(p).encode() + b"\n\n")
                        self.wfile.flush()
                    self.wfile.write(b"data: [DONE]\n\n")
                except OSError:
                    pass                                   # o cliente desligou no meio (limite de raciocínio)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), M)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return ClienteLLM(srv.server_address[1], "chave")

    @staticmethod
    def delta(conteudo=None, raciocinio=None, fim=None):
        d = {}
        if conteudo is not None:
            d["content"] = conteudo
        if raciocinio is not None:
            d["reasoning_content"] = raciocinio
        return {"choices": [{"delta": d, "finish_reason": fim}]}

    def test_junta_pedacos_e_separa_raciocinio(self):
        c = self.servidor([self.delta("<think>"), self.delta("hmm"), self.delta("</think>"), self.delta("Olá"),
                           self.delta(", tudo bem", fim="stop")])
        r = c.conversar([{"role": "user", "content": "oi"}])
        self.assertEqual((r.texto, r.pensamento, r.cortado), ("Olá, tudo bem", "hmm", False))
        self.assertEqual(r.tokens_gerados, 5)

    def servidor_que_le(self, recusa_kwargs=False):
        """Guarda o corpo de cada pedido; com recusa_kwargs, responde 400 a quem mandar chat_template_kwargs."""
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        corpos = []

        class M(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_POST(self):
                corpo = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                corpos.append(corpo)
                if recusa_kwargs and "chat_template_kwargs" in corpo:
                    self.send_response(400)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                dados = json.dumps({"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(dados)))
                self.end_headers()
                self.wfile.write(dados)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), M)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return ClienteLLM(srv.server_address[1], "chave"), corpos

    def test_pede_resposta_direta_sem_raciocinio(self):
        c, corpos = self.servidor_que_le()
        self.assertEqual(c.conversar([{"role": "user", "content": "oi"}]).texto, "ok")
        self.assertEqual(corpos[0]["chat_template_kwargs"], {"enable_thinking": False})

    def test_motor_que_recusa_o_campo_segue_sem_ele(self):
        c, corpos = self.servidor_que_le(recusa_kwargs=True)
        self.assertEqual(c.conversar([{"role": "user", "content": "oi"}]).texto, "ok")
        self.assertEqual(len(corpos), 2)
        self.assertNotIn("chat_template_kwargs", corpos[1])
        c.conversar([{"role": "user", "content": "de novo"}])
        self.assertEqual(len(corpos), 3)                       # não tenta mais o campo recusado

    def test_ao_escrever_recebe_so_a_resposta(self):
        c = self.servidor([self.delta("<think>"), self.delta("segredo"), self.delta("</think>"), self.delta("Olá"),
                           self.delta("\nmun"), self.delta("do", fim="stop")])
        vistos = []
        r = c.conversar([{"role": "user", "content": "oi"}], ao_escrever=vistos.append)
        self.assertEqual(vistos, ["Olá", "Olá\nmun", "Olá\nmundo"])
        self.assertFalse(any("segredo" in v or "think" in v for v in vistos))
        self.assertEqual(r.texto, "Olá\nmundo")

    def test_ao_escrever_com_raciocinio_separado(self):
        c = self.servidor([self.delta(raciocinio="hmm"), self.delta("Resposta", fim="stop")])
        vistos = []
        c.conversar([{"role": "user", "content": "oi"}], ao_escrever=vistos.append)
        self.assertEqual(vistos, ["Resposta"])

    def test_limite_de_raciocinio_interrompe(self):
        c = self.servidor([self.delta(raciocinio="pensando ") for _ in range(500)] + [self.delta("tarde demais")])
        r = c.conversar([{"role": "user", "content": "oi"}], limite_pensamento=50)
        self.assertTrue(r.cortado)
        self.assertEqual(r.texto, "")
        self.assertIn("pensando", r.pensamento)
        self.assertEqual(self.abortos, 1)                   # o motor é mandado parar

    def test_limite_com_think_no_texto(self):
        c = self.servidor([self.delta("<think>")] + [self.delta("blá ") for _ in range(300)])
        r = c.conversar([{"role": "user", "content": "oi"}], limite_pensamento=40)
        self.assertTrue(r.cortado)
        self.assertEqual(r.texto, "")

    def test_resposta_longa_nao_e_cortada_pelo_limite(self):
        c = self.servidor([self.delta("<think>"), self.delta("ok"), self.delta("</think>")]
                          + [self.delta("palavra ") for _ in range(300)])
        r = c.conversar([{"role": "user", "content": "oi"}], limite_pensamento=40)
        self.assertFalse(r.cortado)
        self.assertEqual(self.abortos, 0)
        self.assertTrue(r.texto.startswith("palavra"))

    def test_fim_por_tamanho_marca_cortado(self):
        c = self.servidor([self.delta(raciocinio="x"), self.delta(raciocinio="y", fim="length")])
        self.assertTrue(c.conversar([{"role": "user", "content": "oi"}]).cortado)

    def test_motor_sem_streaming_tambem_funciona(self):
        c = self.servidor([], json_comum={"choices": [{"message": {"content": "<think>a</think>B"}}],
                                          "usage": {"completion_tokens": 7}})
        r = c.conversar([{"role": "user", "content": "oi"}])
        self.assertEqual((r.texto, r.pensamento, r.tokens_gerados), ("B", "a", 7))


if __name__ == "__main__":
    unittest.main()
