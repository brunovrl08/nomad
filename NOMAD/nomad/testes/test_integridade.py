"""Testes da autoproteção (rodam em qualquer sistema)."""
import json
import os
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from nomad import integridade as ig


def montar_nomad(raiz: Path) -> None:
    arquivos = {
        "iniciar_nomad.bat": "@echo off\r\n",
        "nomad/__init__.py": "",
        "nomad/porteiro.py": "print('porteiro')\n",
        "nomad/regras.json": "{}\n",
        "nomad/ferramentas/__init__.py": "",
        "python/python312.dll": "binario",
        "motor/koboldcpp.exe": "motor",
        "pcs/pc-1/logs/hoje.jsonl": "{}\n",
        "quarentena/x.exe.nomad_q": "virus",
        "config/virustotal.json": "{}",
    }
    for rel, conteudo in arquivos.items():
        p = raiz / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(conteudo.encode())
    (raiz / "modelo" / "normal").mkdir(parents=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="nomad_ig_"))
        montar_nomad(self.raiz)
        self.m = ig.gerar_manifesto(self.raiz)
        ig.salvar_manifesto(self.raiz, self.m)

    def tearDown(self):
        shutil.rmtree(self.raiz, ignore_errors=True)

    def verificar(self, **kw):
        return ig.verificar(self.raiz, ig.carregar_manifesto(self.raiz), **kw)

    def tipos(self, r):
        return {(p.tipo, p.caminho) for p in r.problemas}


class TestManifesto(Base):
    def test_ida_e_volta(self):
        m = ig.carregar_manifesto(self.raiz)
        self.assertEqual(m.impressao_digital, self.m.impressao_digital)
        self.assertIn("nomad/porteiro.py", m.arquivos)
        self.assertIn("iniciar_nomad.bat", m.arquivos)

    def test_pastas_de_dados_e_o_proprio_manifesto_ficam_fora(self):
        chaves = set(self.m.arquivos)
        self.assertFalse(any(k.startswith(("pcs/", "quarentena/", "config/")) for k in chaves))
        self.assertNotIn(ig.REL_MANIFESTO, chaves)

    def test_impressao_digital_formato_e_estabilidade(self):
        fp = self.m.impressao_digital
        self.assertRegex(fp, r"^[0-9A-F]{4}(-[0-9A-F]{4}){4}$")
        outro = ig.gerar_manifesto(self.raiz)          # outra data, mesmo conteúdo
        self.assertEqual(outro.impressao_digital, fp)
        (self.raiz / "nomad" / "porteiro.py").write_text("mudou")
        self.assertNotEqual(ig.gerar_manifesto(self.raiz).impressao_digital, fp)

    def test_ausente(self):
        ig.caminho_manifesto(self.raiz).unlink()
        self.assertRaises(ig.ManifestoAusente, ig.carregar_manifesto, self.raiz)

    def test_manifestos_invalidos(self):
        original = json.loads(ig.caminho_manifesto(self.raiz).read_text(encoding="utf-8"))
        sha = "a" * 64

        def com(**mudancas):
            d = json.loads(json.dumps(original))
            for k, v in mudancas.items():
                d[k] = v
            return d

        casos = {
            "corrompido": "{isso não é json",
            "editado à mão": com(arquivos={**original["arquivos"], "nomad/novo.py": {"tamanho": 1, "sha256": sha}}),
            "saindo da raiz": com(arquivos={"../fora.py": {"tamanho": 1, "sha256": sha}}),
            "absoluto": com(arquivos={"C:/Windows/x": {"tamanho": 1, "sha256": sha}}),
            "barra invertida": com(arquivos={"nomad\\x.py": {"tamanho": 1, "sha256": sha}}),
            "pasta de dados": com(arquivos={"pcs/x": {"tamanho": 1, "sha256": sha}}),
            "hash ruim": com(arquivos={"nomad/x.py": {"tamanho": 1, "sha256": "zz"}}),
            "versão": com(versao=99),
            "lista": [],
        }
        for nome, dados in casos.items():
            with self.subTest(caso=nome):
                texto = dados if isinstance(dados, str) else json.dumps(dados)
                ig.caminho_manifesto(self.raiz).write_text(texto, encoding="utf-8")
                self.assertRaises(ig.ManifestoInvalido, ig.carregar_manifesto, self.raiz)

    def test_duplicado_por_maiusculas_e_chave_repetida(self):
        d = json.loads(ig.caminho_manifesto(self.raiz).read_text(encoding="utf-8"))
        e = d["arquivos"]["nomad/porteiro.py"]
        d["arquivos"]["NOMAD/porteiro.py"] = e
        ig.caminho_manifesto(self.raiz).write_text(json.dumps(d), encoding="utf-8")
        self.assertRaises(ig.ManifestoInvalido, ig.carregar_manifesto, self.raiz)
        texto = '{"versao": 1, "versao": 1}'
        ig.caminho_manifesto(self.raiz).write_text(texto, encoding="utf-8")
        self.assertRaises(ig.ManifestoInvalido, ig.carregar_manifesto, self.raiz)

    def test_gravacao_nao_deixa_temporario(self):
        self.assertEqual([p.name for p in (self.raiz / "nomad").iterdir() if p.name.endswith(".tmp")], [])


class TestVerificacao(Base):
    def test_tudo_certo(self):
        r = self.verificar()
        self.assertTrue(r.ok, r.problemas)
        self.assertEqual(r.arquivos_verificados, len(self.m.arquivos))

    def test_alterado(self):
        (self.raiz / "nomad" / "porteiro.py").write_text("print('hackeado')\n")
        r = self.verificar()
        self.assertFalse(r.ok)
        self.assertIn(("alterado", "nomad/porteiro.py"), self.tipos(r))

    def test_mesmo_tamanho_conteudo_diferente(self):
        p = self.raiz / "nomad" / "porteiro.py"
        p.write_bytes(p.read_bytes().replace(b"porteiro", b"PORTEIRO"))
        self.assertIn(("alterado", "nomad/porteiro.py"), self.tipos(self.verificar()))

    def test_adicionado_e_pyc(self):
        (self.raiz / "nomad" / "json.py").write_text("x")
        (self.raiz / "nomad" / "__pycache__").mkdir()
        (self.raiz / "nomad" / "__pycache__" / "porteiro.cpython-312.pyc").write_bytes(b"\0")
        (self.raiz / "python" / "malware.dll").write_bytes(b"MZ")
        r = self.verificar()
        detalhes = {p.caminho: p.detalhe for p in r.problemas if p.tipo == "adicionado"}
        self.assertIn("compilado", detalhes["nomad/__pycache__/porteiro.cpython-312.pyc"])
        self.assertIn("Python", detalhes["nomad/json.py"])
        self.assertIn("programa", detalhes["python/malware.dll"])

    def test_removido(self):
        (self.raiz / "motor" / "koboldcpp.exe").unlink()
        self.assertIn(("removido", "motor/koboldcpp.exe"), self.tipos(self.verificar()))

    def test_dados_podem_mudar(self):
        (self.raiz / "pcs" / "pc-1" / "logs" / "hoje.jsonl").write_text("mudou")
        (self.raiz / "pcs" / "novo.txt").write_text("x")
        (self.raiz / "quarentena" / "outro.nomad_q").write_text("x")
        self.assertTrue(self.verificar().ok)

    def test_maiusculas_nao_importam(self):
        (self.raiz / "nomad" / "porteiro.py").rename(self.raiz / "nomad" / "tmp.py")
        (self.raiz / "nomad" / "tmp.py").rename(self.raiz / "nomad" / "PORTEIRO.py")
        self.assertTrue(self.verificar().ok)

    def test_arquivos_do_explorer_ignorados(self):
        (self.raiz / "nomad" / "Thumbs.db").write_bytes(b"x")
        self.assertTrue(self.verificar().ok)

    @unittest.skipIf(os.name == "nt", "symlink no Windows é testado em test_etapa2_windows")
    def test_links_sao_denunciados(self):
        alvo = Path(tempfile.mkdtemp())
        try:
            os.symlink(alvo, self.raiz / "nomad" / "atalho")
            r = self.verificar()
            self.assertIn(("link", "nomad/atalho"), self.tipos(r))
            self.assertRaises(ig.ErroIntegridade, ig.gerar_manifesto, self.raiz)
        finally:
            shutil.rmtree(alvo)

    @unittest.skipIf(os.name == "nt", "symlink no Windows é testado em test_etapa2_windows")
    def test_pasta_de_dados_trocada_por_link(self):
        shutil.rmtree(self.raiz / "pcs")
        os.symlink(tempfile.gettempdir(), self.raiz / "pcs")
        self.assertIn(("link", "pcs"), self.tipos(self.verificar()))

    def test_verificar_um_arquivo(self):
        m = ig.carregar_manifesto(self.raiz)
        self.assertTrue(ig.verificar_arquivo(self.raiz, m, "motor/koboldcpp.exe"))
        self.assertTrue(ig.verificar_arquivo(self.raiz, m, "MOTOR\\koboldcpp.exe"))
        (self.raiz / "motor" / "koboldcpp.exe").write_text("outro")
        self.assertFalse(ig.verificar_arquivo(self.raiz, m, "motor/koboldcpp.exe"))
        self.assertFalse(ig.verificar_arquivo(self.raiz, m, "nomad/inexistente.py"))

    def test_relatorio(self):
        (self.raiz / "nomad" / "porteiro.py").write_text("x")
        linhas = ig.relatorio_problemas(self.verificar())
        self.assertTrue(any("ALTERADOS" in l for l in linhas))


class TestArquivosGrandes(unittest.TestCase):
    """Modelos grandes: hash por blocos e conferência por amostragem."""

    BLOCO = 1024
    LIMITE = 4096

    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="nomad_grande_"))
        (self.raiz / "nomad").mkdir()
        (self.raiz / "modelo").mkdir()
        self.modelo = self.raiz / "modelo" / "qwen.gguf"
        self.modelo.write_bytes(os.urandom(self.BLOCO * 20 + 100))     # 21 blocos
        (self.raiz / "nomad" / "a.py").write_text("x")
        self.m = ig.gerar_manifesto(self.raiz, limite_grande=self.LIMITE, tamanho_bloco=self.BLOCO)
        ig.salvar_manifesto(self.raiz, self.m)

    def tearDown(self):
        shutil.rmtree(self.raiz, ignore_errors=True)

    def corromper(self, posicao):
        with open(self.modelo, "r+b") as f:
            f.seek(posicao)
            b = f.read(1)
            f.seek(posicao)
            f.write(bytes([b[0] ^ 0xFF]))

    def test_blocos_registrados(self):
        e = self.m.arquivos["modelo/qwen.gguf"]
        self.assertEqual(len(e.blocos), 21)
        self.assertIsNone(self.m.arquivos["nomad/a.py"].blocos)
        ig.carregar_manifesto(self.raiz)   # valida a contagem de blocos

    def test_rapida_ok_e_marcada_como_amostragem(self):
        r = ig.verificar(self.raiz, self.m, modo="inicio")
        self.assertTrue(r.ok)
        self.assertEqual(r.por_amostragem, ("modelo/qwen.gguf",))
        self.assertLess(r.bytes_lidos, self.modelo.stat().st_size)

    def test_rapida_sempre_confere_inicio_e_fim(self):
        self.corromper(self.modelo.stat().st_size - 1)
        r = ig.verificar(self.raiz, self.m, modo="inicio", blocos_sorteados=0)
        self.assertFalse(r.ok)

    def test_rapida_pega_bloco_sorteado(self):
        self.corromper(self.BLOCO * 7 + 5)
        r = ig.verificar(self.raiz, self.m, modo="inicio", blocos_sorteados=21, sorteio=random.Random(1))
        self.assertFalse(r.ok)

    def test_completa_pega_qualquer_byte(self):
        self.corromper(self.BLOCO * 11 + 3)
        r = ig.verificar(self.raiz, self.m, modo="completo")
        self.assertFalse(r.ok)
        self.assertEqual(r.por_amostragem, ())

    def test_tamanho_diferente_e_detectado_na_rapida(self):
        with open(self.modelo, "ab") as f:
            f.write(b"x")
        self.assertFalse(ig.verificar(self.raiz, self.m, modo="inicio", blocos_sorteados=0).ok)


class TestAssinatura(Base):
    def test_cancelada_nao_grava(self):
        (self.raiz / "nomad" / "porteiro.py").write_text("nova versão")
        mensagens = []
        assinou = ig.assinar(self.raiz, lambda _p: "assinar", mensagens.append)   # minúsculas não valem
        self.assertFalse(assinou)
        self.assertEqual(ig.carregar_manifesto(self.raiz).impressao_digital, self.m.impressao_digital)
        self.assertTrue(any("nomad/porteiro.py" in m for m in mensagens))

    def test_confirmada_grava_e_mostra_impressao_nova(self):
        (self.raiz / "nomad" / "porteiro.py").write_text("nova versão")
        mensagens = []
        self.assertTrue(ig.assinar(self.raiz, lambda _p: "ASSINAR", mensagens.append))
        novo = ig.carregar_manifesto(self.raiz)
        self.assertNotEqual(novo.impressao_digital, self.m.impressao_digital)
        self.assertTrue(any(novo.impressao_digital in m for m in mensagens))
        self.assertTrue(self.verificar().ok)

    def test_nada_mudou(self):
        mensagens = []
        self.assertFalse(ig.assinar(self.raiz, lambda _p: self.fail("não deveria perguntar"), mensagens.append))
        self.assertTrue(any("Nada mudou" in m for m in mensagens))

    def test_sem_manifesto_anterior(self):
        ig.caminho_manifesto(self.raiz).unlink()
        mensagens = []
        self.assertTrue(ig.assinar(self.raiz, lambda _p: "ASSINAR", mensagens.append))
        self.assertTrue(any("primeira assinatura" in m for m in mensagens))


if __name__ == "__main__":
    unittest.main()
