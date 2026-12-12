"""Etapa A.2: a assinatura oficial só existe no GitHub (assinar.py) e a chave nasce no gerar_chave.py.

Os dois scripts ficam na raiz do repositório, fora da pasta NOMAD. Fora do código-fonte
(no app público, por exemplo), estes testes são pulados.
"""
import contextlib
import importlib.util
import io
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from nomad import atualizacao as at
from nomad import ed25519, integridade

RAIZ_REAL = Path(__file__).resolve().parents[2]
REPO = RAIZ_REAL.parent
SEMENTE = b"s" * 32
PUBLICA = ed25519.chave_publica(SEMENTE)


def carregar(nome):
    caminho = REPO / f"{nome}.py"
    if not caminho.is_file():
        raise unittest.SkipTest(f"{nome}.py só existe no código-fonte")
    spec = importlib.util.spec_from_file_location(f"{nome}_nomad", caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def zip_publico(extra=None):
    arquivos = {"nomad/__init__.py": 'VERSAO = "7.5"\n', "nomad/inicio.py": "#\n", "nomad/integridade.py": "#\n",
                "nomad/chave_publica.py": "#\n", "README.md": "r\n",
                "nomad/distribuicao.py": '"""Nomad"""\nDESENVOLVEDOR = False\n'}
    arquivos.update(extra or {})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for rel, c in arquivos.items():
            z.writestr("NOMAD/" + rel, c)
    return buf.getvalue()


class TestAssinar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = carregar("assinar")

    def setUp(self):
        self.pasta = Path(tempfile.mkdtemp(prefix="nomad_assinar_"))
        self.addCleanup(shutil.rmtree, self.pasta, True)

    def zip_em_disco(self, extra=None):
        p = self.pasta / "NOMAD_7.5_publica.zip"
        p.write_bytes(zip_publico(extra))
        return p

    def test_ler_semente(self):
        self.assertEqual(self.a.ler_semente({self.a.VARIAVEL: SEMENTE.hex()}), SEMENTE)
        self.assertEqual(self.a.ler_semente({self.a.VARIAVEL: f"  {SEMENTE.hex()}\n"}), SEMENTE)
        for ruim in ({}, {self.a.VARIAVEL: ""}, {self.a.VARIAVEL: "xyz"}, {self.a.VARIAVEL: "ab" * 31}):
            with self.subTest(ruim=ruim):
                self.assertRaises(self.a.ErroAssinar, self.a.ler_semente, ruim)

    def test_assina_e_o_nomad_aceita_como_oficial(self):
        destino = self.a.assinar(self.zip_em_disco(), self.pasta / "saida", SEMENTE, PUBLICA)
        self.assertEqual(destino.name, "NOMAD_7.5.nomad")
        aberto = at.abrir(destino.read_bytes(), PUBLICA)
        self.assertTrue(aberto.oficial)
        entradas = integridade.entradas_de_bytes(aberto.conteudo.arquivos)
        self.assertTrue(integridade.conferir_assinatura(PUBLICA, entradas, aberto.assinatura_codigo))
        self.assertFalse(at.abrir(destino.read_bytes(), ed25519.chave_publica(b"o" * 32)).oficial)

    def test_chave_que_nao_bate_com_o_codigo_nao_assina(self):
        outra = ed25519.chave_publica(b"o" * 32)
        self.assertRaises(self.a.ErroAssinar, self.a.assinar, self.zip_em_disco(), self.pasta / "saida", SEMENTE, outra)
        self.assertFalse((self.pasta / "saida").exists())

    def test_so_assina_a_versao_publica(self):
        for extra in ({"nomad/distribuicao.py": '"""Nomad"""\nDESENVOLVEDOR = True\n'},
                      {"nomad/testes/test_x.py": "#\n"}):
            with self.subTest(extra=extra):
                self.assertRaises(self.a.ErroAssinar, self.a.assinar, self.zip_em_disco(extra),
                                  self.pasta / "saida", SEMENTE, PUBLICA)

    def test_extras(self):
        self.assertEqual(self.a.ler_extras(self.pasta / "nao_existe.json"), [])
        (self.pasta / "extras.json").write_text('{"arquivos": [{"caminho": "modelo/lite/m.gguf", "tamanho": 3, '
                                                '"sha256": "' + "a" * 64 + '"}]}', encoding="utf-8")
        extras = self.a.ler_extras(self.pasta / "extras.json")
        self.assertEqual([e.caminho for e in extras], ["modelo/lite/m.gguf"])
        destino = self.a.assinar(self.zip_em_disco(), self.pasta / "saida", SEMENTE, PUBLICA, extras)
        self.assertEqual(at.abrir(destino.read_bytes(), PUBLICA).extras, tuple(extras))

    def test_main_nunca_mostra_a_chave(self):
        zip_ = self.zip_em_disco()
        saida = io.StringIO()
        antes = os.environ.get(self.a.VARIAVEL)
        os.environ[self.a.VARIAVEL] = SEMENTE.hex()
        try:
            with contextlib.redirect_stdout(saida):
                codigo = self.a.main([str(zip_), str(self.pasta / "saida")])
        finally:
            if antes is None:
                del os.environ[self.a.VARIAVEL]
            else:
                os.environ[self.a.VARIAVEL] = antes
        # A chave pública do código de verdade não é a de teste: o script para sem assinar.
        self.assertEqual(codigo, 1)
        self.assertIn("NÃO corresponde", saida.getvalue())
        self.assertNotIn(SEMENTE.hex(), saida.getvalue())


class TestPublicaDeVerdade(unittest.TestCase):
    """construir.py publica → assinar.py: o mesmo caminho do GitHub Actions."""

    def test_construir_e_assinar(self):
        construir, a = carregar("construir"), carregar("assinar")
        dist = Path(tempfile.mkdtemp(prefix="nomad_publicar_"))
        self.addCleanup(shutil.rmtree, dist, True)
        _pasta, zip_ = construir.construir("publica", dist, RAIZ_REAL)
        destino = a.assinar(zip_, dist / "release", SEMENTE, PUBLICA)
        aberto = at.abrir(destino.read_bytes(), PUBLICA)
        self.assertTrue(aberto.oficial)
        self.assertTrue(at.eh_pacote_publico(aberto.conteudo))
        self.assertFalse(any(r.startswith("nomad/testes/") for r in aberto.conteudo.arquivos))
        self.assertEqual(aberto.conteudo.versao, at.versao_instalada(RAIZ_REAL))


class TestGerarChave(unittest.TestCase):
    def test_gera_par_valido_e_nao_grava_nada(self):
        g = carregar("gerar_chave")
        pasta = Path(tempfile.mkdtemp(prefix="nomad_chave_"))
        self.addCleanup(shutil.rmtree, pasta, True)
        antes = os.getcwd()
        os.chdir(pasta)
        saida = io.StringIO()
        try:
            with contextlib.redirect_stdout(saida):
                self.assertEqual(g.main(), 0)
        finally:
            os.chdir(antes)
        self.assertEqual(list(pasta.iterdir()), [])                      # nada gravado
        hexas = [linha.strip() for linha in saida.getvalue().splitlines()
                 if len(linha.strip()) == 64 and all(c in "0123456789abcdef" for c in linha.strip())]
        self.assertEqual(len(hexas), 2)
        secreta, publica = (bytes.fromhex(h) for h in hexas)
        self.assertEqual(ed25519.chave_publica(secreta), publica)


if __name__ == "__main__":
    unittest.main()
