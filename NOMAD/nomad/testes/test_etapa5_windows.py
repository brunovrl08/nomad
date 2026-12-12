"""Testes da Etapa 5 contra o Windows REAL (só rodam no Windows)."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

NO_WINDOWS = os.name == "nt"
RAIZ = Path(__file__).resolve().parents[2]
FALSO = str(Path(__file__).with_name("motor_falso.py"))


@unittest.skipUnless(NO_WINDOWS, "testes reais só rodam no Windows")
class TestEtapa5Windows(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(tempfile.mkdtemp(prefix="nomad_e5_"))
        (self.pasta / "nota.txt").write_text("conteúdo de teste", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.pasta, ignore_errors=True)

    def test_porteiro_real_e_ferramentas(self):
        from nomad.catalogo import Nivel
        from nomad.ferramentas import EXECUTORES
        from nomad.sessao import criar_porteiro
        porteiro, aviso = criar_porteiro(RAIZ)
        self.assertIsNotNone(porteiro, aviso)
        d = porteiro.avaliar({"ferramenta": "arquivos", "acao": "listar",
                              "argumentos": {"pasta": str(self.pasta).replace("\\", "/")}})
        self.assertEqual(d.nivel, Nivel.LIVRE, d.motivos)
        self.assertIn("nota.txt", EXECUTORES["arquivos.listar"](d.argumentos))
        d = porteiro.avaliar({"ferramenta": "arquivos", "acao": "ler",
                              "argumentos": {"caminho": str(self.pasta / "nota.txt")}})
        self.assertIn("conteúdo de teste", EXECUTORES["arquivos.ler"](d.argumentos))
        d = porteiro.avaliar({"ferramenta": "arquivos", "acao": "apagar",
                              "argumentos": {"caminhos": ["C:/Windows/System32"]}})
        self.assertEqual(d.nivel, Nivel.BLOQUEADO)

    def test_pastas_do_usuario(self):
        from nomad.prompts import pastas_do_usuario
        pastas = pastas_do_usuario()
        self.assertIn("Área de Trabalho", pastas)
        self.assertTrue(Path(pastas["Pasta do usuário"]).is_dir())

    def test_job_object_encerra_o_motor(self):
        from nomad.motor import Motor
        with mock.patch.dict(os.environ, {"NOMAD_TESTE_RESPOSTAS": json.dumps([])}):
            m = Motor(self.pasta, "motor/k.exe", "modelo/x.gguf", 4096, "cuda", self.pasta / "logs",
                      comando_teste=[sys.executable, "-I", FALSO])
            m.iniciar()
            m.esperar(30)
        try:
            self.assertEqual(m.estado.situacao, "pronto", m.estado.detalhe)
            self.assertIsNotNone(m._job, "o Job Object não foi criado")
        finally:
            m.parar()
        self.assertIsNotNone(m._processo.poll())          # o processo terminou mesmo
