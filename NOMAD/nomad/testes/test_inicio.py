"""Testes do importador verificado e do fluxo de inicialização (rodam em qualquer sistema)."""
import hashlib
import importlib
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from nomad.inicio import ImportadorVerificado, ler_hashes_do_manifesto

PACOTE = "nomadteste"   # nome separado, para não mexer no pacote "nomad" já carregado nos testes


def sha(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()


class TestImportadorVerificado(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="nomad_imp_"))
        pkg = self.raiz / PACOTE
        (pkg / "sub").mkdir(parents=True)
        self.codigos = {
            f"{PACOTE}/__init__.py": "VALOR = 1\n",
            f"{PACOTE}/modulo.py": "from . import VALOR\nRESULTADO = VALOR + 1\n",
            f"{PACOTE}/sub/__init__.py": "",
            f"{PACOTE}/sub/interno.py": "OK = True\n",
        }
        for rel, codigo in self.codigos.items():
            # write_bytes: no Windows, write_text trocaria "\n" por "\r\n" e o hash mudaria.
            (self.raiz / rel).write_bytes(codigo.encode("utf-8"))
        self.hashes = {rel.casefold(): sha(c) for rel, c in self.codigos.items()}
        self.importador = None

    def tearDown(self):
        if self.importador in sys.meta_path:
            sys.meta_path.remove(self.importador)
        for nome in [n for n in sys.modules if n == PACOTE or n.startswith(PACOTE + ".")]:
            del sys.modules[nome]
        shutil.rmtree(self.raiz, ignore_errors=True)

    def instalar(self, hashes):
        self.importador = ImportadorVerificado(self.raiz, hashes, pacote=PACOTE)
        sys.meta_path.insert(0, self.importador)

    def test_carrega_codigo_verificado(self):
        self.instalar(self.hashes)
        m = importlib.import_module(f"{PACOTE}.modulo")
        self.assertEqual(m.RESULTADO, 2)
        self.assertTrue(importlib.import_module(f"{PACOTE}.sub.interno").OK)

    def test_recusa_arquivo_alterado(self):
        (self.raiz / PACOTE / "modulo.py").write_text("RESULTADO = 'hackeado'\n", encoding="utf-8")
        self.instalar(self.hashes)
        with self.assertRaises(ImportError) as ctx:
            importlib.import_module(f"{PACOTE}.modulo")
        self.assertIn("alterado", str(ctx.exception))

    def test_recusa_modulo_fora_do_manifesto(self):
        (self.raiz / PACOTE / "plantado.py").write_text("X = 1\n", encoding="utf-8")
        self.instalar(self.hashes)
        with self.assertRaises(ImportError):
            importlib.import_module(f"{PACOTE}.plantado")

    def test_nao_deixa_outro_importador_procurar(self):
        self.instalar(self.hashes)
        with self.assertRaises(ModuleNotFoundError):
            importlib.import_module(f"{PACOTE}.nao_existe")

    def test_ignora_pyc_plantado(self):
        cache = self.raiz / PACOTE / "__pycache__"
        cache.mkdir()
        (cache / f"modulo.cpython-{sys.version_info[0]}{sys.version_info[1]}.pyc").write_bytes(b"lixo")
        self.instalar(self.hashes)
        self.assertEqual(importlib.import_module(f"{PACOTE}.modulo").RESULTADO, 2)

    def test_modo_sem_verificacao(self):
        (self.raiz / PACOTE / "modulo.py").write_text("RESULTADO = 99\n", encoding="utf-8")
        self.instalar(None)
        self.assertEqual(importlib.import_module(f"{PACOTE}.modulo").RESULTADO, 99)

    def test_nao_interfere_em_outros_pacotes(self):
        self.instalar(self.hashes)
        self.assertIsNone(self.importador.find_spec("json"))
        self.assertIsNone(self.importador.find_spec(PACOTE + "x"))


class TestLeituraMinimaDoManifesto(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="nomad_man_"))
        (self.raiz / "nomad").mkdir()

    def tearDown(self):
        shutil.rmtree(self.raiz, ignore_errors=True)

    def test_estados(self):
        self.assertEqual(ler_hashes_do_manifesto(self.raiz), (None, "ausente"))
        p = self.raiz / "nomad" / "manifesto.json"
        p.write_text("{quebrado", encoding="utf-8")
        self.assertEqual(ler_hashes_do_manifesto(self.raiz), (None, "inválido"))
        p.write_text('{"arquivos": {"nomad/A.py": {"sha256": "abc"}}}', encoding="utf-8")
        self.assertEqual(ler_hashes_do_manifesto(self.raiz), ({"nomad/a.py": "abc"}, None))


if __name__ == "__main__":
    unittest.main()
