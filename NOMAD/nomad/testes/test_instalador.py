"""Etapa E (8.1): a pasta do instalador e o script do Inno Setup.

O instalador de verdade é montado e testado (instalar, abrir, desinstalar) no GitHub
Actions, num Windows; aqui se testa a lógica, em qualquer sistema.
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from nomad import atualizacao as at
from nomad import integridade, local
from nomad.testes.test_assinatura_github import PUBLICA, REPO, RAIZ_REAL, SEMENTE, carregar


class TestMontarInstalador(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = carregar("montar_instalador")
        cls.construir, cls.assinar = carregar("construir"), carregar("assinar")
        cls.dist = Path(tempfile.mkdtemp(prefix="nomad_instalador_"))
        _pasta, cls.zip = cls.construir.construir("publica", cls.dist, RAIZ_REAL)
        cls.pacote = cls.assinar.assinar(cls.zip, cls.dist / "release", SEMENTE, PUBLICA)
        cls.python = cls.dist / "python"
        cls.python.mkdir()
        for nome in ("python.exe", "pythonw.exe", "python312.zip", "python312._pth"):
            (cls.python / nome).write_bytes(b"x")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dist, ignore_errors=True)

    def test_pacote_oficial_vira_instalacao_oficial(self):
        app, versao, oficial = self.m.montar(self.pacote, self.python, self.dist / "inst1", exigir_oficial=True,
                                             chave=PUBLICA)
        self.assertTrue(oficial)
        self.assertEqual(versao, at.versao_instalada(RAIZ_REAL))
        self.assertTrue((app / "python" / "pythonw.exe").is_file())
        self.assertTrue((app / "nomad" / "inicio.py").is_file())
        manifesto = integridade.carregar_manifesto(app)
        self.assertIn("python/pythonw.exe", manifesto.arquivos)              # o Python também é conferido
        self.assertEqual(integridade.estado_assinatura(manifesto, PUBLICA), "oficial")
        self.assertFalse(any(r.startswith("nomad/testes/") for r in manifesto.arquivos))

    def test_instalacao_json_criado_pelo_instalador_nao_quebra_a_integridade(self):
        app, _v, _o = self.m.montar(self.pacote, self.python, self.dist / "inst2", chave=PUBLICA)
        self.assertTrue(local.portatil(app))
        (app / "instalacao.json").write_text(json.dumps({"versao": "8.1"}), encoding="utf-8")
        self.assertTrue(local.instalado(app))
        manifesto = integridade.carregar_manifesto(app)
        self.assertTrue(integridade.verificar(app, manifesto).ok)
        for pasta in ("pcs", "quarentena", "config"):                         # dados de uso também não quebram
            (app / pasta).mkdir()
            (app / pasta / "x.json").write_text("{}", encoding="utf-8")
        self.assertTrue(integridade.verificar(app, manifesto).ok)

    def test_zip_sem_assinatura_vira_nao_oficial_e_nao_passa_como_oficial(self):
        app, _v, oficial = self.m.montar(self.zip, self.python, self.dist / "inst3", chave=PUBLICA)
        self.assertFalse(oficial)
        with self.assertRaises(self.m.ErroInstalador):
            self.m.montar(self.zip, self.python, self.dist / "inst4", exigir_oficial=True, chave=PUBLICA)

    def test_pacote_de_outra_chave_nao_e_oficial(self):
        outra = bytes(range(32))
        from nomad import ed25519
        with self.assertRaises(self.m.ErroInstalador):
            self.m.montar(self.pacote, self.python, self.dist / "inst5", exigir_oficial=True,
                          chave=ed25519.chave_publica(outra))

    def test_sem_python_portatil_para(self):
        with self.assertRaises(self.m.ErroInstalador):
            self.m.montar(self.pacote, self.dist / "nao_existe", self.dist / "inst6", chave=PUBLICA)


class TestScriptDoInstalador(unittest.TestCase):
    """O que o nomad.iss precisa garantir (lido como texto)."""

    @classmethod
    def setUpClass(cls):
        caminho = REPO / "instalador" / "nomad.iss"
        if not caminho.is_file():
            raise unittest.SkipTest("o instalador só existe no código-fonte")
        cls.iss = caminho.read_text(encoding="utf-8")

    def test_sem_administrador_e_na_pasta_do_usuario(self):
        self.assertIn("PrivilegesRequired=lowest", self.iss)
        self.assertIn(r"DefaultDirName={localappdata}\Nomad", self.iss)
        self.assertNotIn("PrivilegesRequiredOverridesAllowed", self.iss)

    def test_atalhos_abrem_o_pythonw_assinado_com_o_inicio_verificado(self):
        self.assertIn(r'Filename: "{app}\python\pythonw.exe"', self.iss)
        self.assertIn(r'-I -B -X utf8 ""{app}\nomad\inicio.py"" --janela', self.iss)
        self.assertIn(r'""{app}\nomad\atualizar.py""', self.iss)
        self.assertIn("AppUserModelID: \"brunovrl08.Nomad\"", self.iss)

    def test_codigo_antigo_sai_antes_e_os_dados_ficam(self):
        self.assertIn(r'Type: filesandordirs; Name: "{app}\nomad"', self.iss)
        self.assertIn(r'Type: filesandordirs; Name: "{app}\python"', self.iss)
        for dados in ("pcs", "quarentena", "config", "motor", "modelo"):
            self.assertNotIn(f'Name: "{{app}}\\{dados}"', self.iss)          # nunca apagados sem perguntar

    def test_desinstalador_fora_da_pasta_do_nomad(self):
        self.assertIn(r"UninstallFilesDir={localappdata}\NomadDesinstalar", self.iss)

    def test_cria_o_instalacao_json(self):
        self.assertIn("instalacao.json", self.iss)


class TestIdentidadeNaBarraDeTarefas(unittest.TestCase):
    def test_mesma_identidade_no_codigo_e_no_atalho(self):
        from nomad import aparencia
        self.assertEqual(aparencia.ID_APLICATIVO, "brunovrl08.Nomad")
        self.assertFalse(aparencia.definir_identidade("x") if __import__("os").name != "nt" else False)
