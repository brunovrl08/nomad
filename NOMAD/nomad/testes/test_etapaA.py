"""Etapa A: modo instalado x portátil, manifesto assinado, distribuição pública x desenvolvedor.

Rodam em qualquer sistema. O teste do construir.py só roda no código-fonte (fora do app público).
"""
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from nomad import atualizacao as at
from nomad import distribuicao, ed25519, edicoes, integridade, local
from nomad import inicio
from nomad.main import POR_NOME

RAIZ_REAL = Path(__file__).resolve().parents[2]
CONSTRUIR = RAIZ_REAL.parent / "construir.py"
CHAVE = b"c" * 32
PUB = ed25519.chave_publica(CHAVE)
PUB_OUTRA = ed25519.chave_publica(b"d" * 32)


def gravar(raiz: Path, arquivos: dict) -> None:
    for rel, conteudo in arquivos.items():
        p = raiz / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(conteudo if isinstance(conteudo, bytes) else conteudo.encode("utf-8"))


class TestModo(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="nomad_modo_"))
        (self.raiz / "nomad").mkdir()

    def tearDown(self):
        shutil.rmtree(self.raiz, ignore_errors=True)

    def test_sem_arquivo_e_portatil(self):
        self.assertEqual(local.modo(self.raiz), local.PORTATIL)
        self.assertTrue(local.portatil(self.raiz))
        self.assertEqual(local.ler_instalacao(self.raiz), {})

    def test_com_arquivo_e_instalado(self):
        gravar(self.raiz, {"instalacao.json": json.dumps({"versao": "7.4"})})
        self.assertTrue(local.instalado(self.raiz))
        self.assertEqual(local.ler_instalacao(self.raiz), {"versao": "7.4"})

    def test_instalacao_ilegivel_continua_instalado_mas_sem_dados(self):
        gravar(self.raiz, {"instalacao.json": "isto não é json"})
        self.assertTrue(local.instalado(self.raiz))
        self.assertEqual(local.ler_instalacao(self.raiz), {})

    def test_pasta_com_o_nome_nao_conta(self):
        (self.raiz / "instalacao.json").mkdir()
        self.assertTrue(local.portatil(self.raiz))

    @unittest.skipIf(os.name == "nt", "criar symlink no Windows exige permissão")
    def test_link_nao_conta(self):
        gravar(self.raiz, {"outro.json": "{}"})
        os.symlink(self.raiz / "outro.json", self.raiz / "instalacao.json")
        self.assertTrue(local.portatil(self.raiz))

    def test_instalacao_fica_fora_do_manifesto_so_na_raiz(self):
        gravar(self.raiz, {"nomad/a.py": "A = 1\n", "instalacao.json": "{}", "nomad/instalacao.json": "{}"})
        nomes = set(integridade.listar_arquivos(self.raiz).arquivos.values())
        self.assertNotIn("instalacao.json", nomes)          # o da raiz é do instalador
        self.assertIn("nomad/instalacao.json", nomes)       # em outro lugar, é um arquivo estranho como qualquer outro


class TestManifestoAssinado(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="nomad_assin_"))
        gravar(self.raiz, {"nomad/__init__.py": 'VERSAO = "7.4"\n', "nomad/porteiro.py": "# porteiro\n",
                           "motor/koboldcpp.exe": b"MOTOR", "iniciar_nomad.bat": "@echo off\r\n"})

    def tearDown(self):
        shutil.rmtree(self.raiz, ignore_errors=True)

    def assinado(self):
        m = integridade.gerar_manifesto(self.raiz)
        return integridade.com_assinatura(m, PUB, [integridade.assinar_codigo(CHAVE, m.arquivos.values())])

    def test_estados(self):
        m = integridade.gerar_manifesto(self.raiz)
        self.assertEqual(integridade.estado_assinatura(m, PUB), "ausente")
        m = self.assinado()
        self.assertEqual(integridade.estado_assinatura(m, PUB), "oficial")
        self.assertEqual(integridade.estado_assinatura(m, PUB_OUTRA), "invalida")

    def test_ida_e_volta_no_disco(self):
        integridade.salvar_manifesto(self.raiz, self.assinado())
        lido = integridade.carregar_manifesto(self.raiz)
        self.assertEqual(integridade.estado_assinatura(lido, PUB), "oficial")

    def test_codigo_trocado_com_manifesto_refeito_e_detectado(self):
        """O ataque que o manifesto assinado barra: trocar o código E refazer o manifesto."""
        assinatura = self.assinado().assinatura
        gravar(self.raiz, {"nomad/porteiro.py": "# porteiro sem regras\n"})
        refeito = integridade.gerar_manifesto(self.raiz)
        from dataclasses import replace
        self.assertEqual(integridade.estado_assinatura(replace(refeito, assinatura=assinatura), PUB), "invalida")

    def test_arquivo_novo_no_codigo_invalida(self):
        assinatura = self.assinado().assinatura
        gravar(self.raiz, {"nomad/plantado.py": "X = 1\n"})
        from dataclasses import replace
        refeito = replace(integridade.gerar_manifesto(self.raiz), assinatura=assinatura)
        self.assertEqual(integridade.estado_assinatura(refeito, PUB), "invalida")

    def test_motor_fora_do_codigo_nao_muda_a_assinatura(self):
        assinatura = self.assinado().assinatura
        gravar(self.raiz, {"motor/koboldcpp.exe": b"OUTRO MOTOR", "modelo/lite/m.gguf": b"M"})
        from dataclasses import replace
        refeito = replace(integridade.gerar_manifesto(self.raiz), assinatura=assinatura)
        self.assertEqual(integridade.estado_assinatura(refeito, PUB), "oficial")

    def test_assinatura_malformada_e_recusada(self):
        integridade.salvar_manifesto(self.raiz, integridade.gerar_manifesto(self.raiz))
        p = integridade.caminho_manifesto(self.raiz)
        for ruim in ("xyz", "A" * 128, 12, "0" * 127):
            with self.subTest(ruim=ruim):
                dados = json.loads(p.read_text(encoding="utf-8"))
                dados["assinatura_codigo"] = ruim
                p.write_text(json.dumps(dados), encoding="utf-8")
                self.assertRaises(integridade.ManifestoInvalido, integridade.carregar_manifesto, self.raiz)

    def test_com_assinatura_escolhe_a_que_confere(self):
        m = integridade.gerar_manifesto(self.raiz)
        boa = integridade.assinar_codigo(CHAVE, m.arquivos.values())
        ruim = integridade.assinar_codigo(b"e" * 32, m.arquivos.values())
        self.assertEqual(integridade.com_assinatura(m, PUB, [None, ruim, boa]).assinatura, boa)
        self.assertIsNone(integridade.com_assinatura(m, PUB, [None, ruim]).assinatura)

    def test_assinar_com_semente(self):
        respostas = iter(["ASSINAR"])
        saida = []
        self.assertTrue(integridade.assinar(self.raiz, lambda _p: next(respostas), saida.append, semente=CHAVE))
        self.assertEqual(integridade.estado_assinatura(integridade.carregar_manifesto(self.raiz), PUB), "oficial")
        # Sem nada mudado e já assinado: não pede de novo.
        self.assertFalse(integridade.assinar(self.raiz, lambda _p: "", saida.append, semente=CHAVE))


class TestPacoteComAssinaturaDoCodigo(unittest.TestCase):
    def zip_(self, extra=None):
        arquivos = {"nomad/__init__.py": 'VERSAO = "9.9"\n', "nomad/inicio.py": "#\n",
                    "nomad/integridade.py": "#\n", "nomad/chave_publica.py": "#\n", "README.md": "r\n"}
        arquivos.update(extra or {})
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for rel, c in arquivos.items():
                z.writestr("NOMAD/" + rel, c)
        return buf.getvalue()

    def test_pacote_leva_a_assinatura_e_ela_confere(self):
        pacote, conteudo = at.criar_pacote(self.zip_(), CHAVE)
        aberto = at.abrir(pacote, PUB)
        self.assertTrue(aberto.oficial)
        entradas = integridade.entradas_de_bytes(conteudo.arquivos)
        self.assertTrue(integridade.conferir_assinatura(PUB, entradas, aberto.assinatura_codigo))
        # O README (fora de nomad/) não entra na assinatura do código.
        self.assertNotIn("README.md", [e.caminho for e in integridade.entradas_de_codigo(entradas)])

    def test_assinatura_do_codigo_que_nao_confere_e_recusada(self):
        """Mesmo com o cabeçalho assinado pelo autor, uma assinatura de código errada não passa."""
        original = at.assinar_codigo
        with mock.patch.object(at, "assinar_codigo", lambda s, e: original(b"e" * 32, e)):
            pacote, _ = at.criar_pacote(self.zip_(), CHAVE)
        self.assertRaises(at.ErroAtualizacao, at.abrir_pacote, pacote, PUB)

    def test_pacote_publico_ou_de_desenvolvedor(self):
        _, conteudo = at.criar_pacote(self.zip_({"nomad/distribuicao.py": "x\nDESENVOLVEDOR = False\n"}), CHAVE)
        self.assertTrue(at.eh_pacote_publico(conteudo))
        _, conteudo = at.criar_pacote(self.zip_({"nomad/distribuicao.py": "x\r\nDESENVOLVEDOR = True\r\n"}), CHAVE)
        self.assertFalse(at.eh_pacote_publico(conteudo))
        self.assertFalse(at.eh_pacote_publico(at.criar_pacote(self.zip_(), CHAVE)[1]))

    def test_zip_sem_chave_publica_nao_e_o_nomad(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for rel in ("nomad/__init__.py", "nomad/inicio.py", "nomad/integridade.py", "nomad/porteiro.py"):
                z.writestr(rel, 'VERSAO = "9.9"\n')
        self.assertRaises(at.ErroAtualizacao, at.ler_zip, buf.getvalue())


class TestDistribuicaoPublica(unittest.TestCase):
    def setUp(self):
        trava = mock.patch.object(distribuicao, "DESENVOLVEDOR", False)
        trava.start()
        self.addCleanup(trava.stop)

    def menu(self, *respostas):
        fila, saida = list(respostas), []
        codigo = edicoes.menu("normal", "ok", lambda _p: fila.pop(0), saida.append, lambda: True, lambda: None)
        return codigo, "\n".join(saida)

    def test_menu_sem_nomad_d(self):
        codigo, texto = self.menu("3", "d", "nomad-d", "")
        self.assertEqual(codigo, "p")                       # 3, d e nomad-d são inválidos; Enter = recomendada
        self.assertNotIn("nomad-D", texto)
        self.assertEqual(texto.count("Opção inválida. Digite 1, 2 ou 0."), 3)

    def test_menu_com_nomad_d_na_dev(self):
        with mock.patch.object(distribuicao, "DESENVOLVEDOR", True):
            self.assertEqual(self.menu("3")[0], "d")

    def test_comandos(self):
        self.assertEqual(distribuicao.edicoes_disponiveis(), ("p", "l", "0"))
        raiz = Path(tempfile.mkdtemp(prefix="nomad_cmd_"))
        self.addCleanup(shutil.rmtree, raiz, True)
        for nome in ("/assinar_manifesto", "/proteger", "/destravar"):
            self.assertFalse(POR_NOME[nome].existe(raiz), nome)
        self.assertTrue(POR_NOME["/logs"].existe(raiz))
        self.assertFalse(POR_NOME["/logs"].desenvolvedor)   # o /logs é de todo mundo

    def test_na_dev_comandos_de_manutencao(self):
        with mock.patch.object(distribuicao, "DESENVOLVEDOR", True):
            self.assertFalse(POR_NOME["/logs"].desenvolvedor)
            self.assertTrue(POR_NOME["/assinar_manifesto"].desenvolvedor)
            self.assertNotIn("/empacotar", POR_NOME)                       # a assinatura só existe no GitHub

    def test_proteger_so_no_portatil(self):
        raiz = Path(tempfile.mkdtemp(prefix="nomad_cmd_"))
        self.addCleanup(shutil.rmtree, raiz, True)
        with mock.patch.object(distribuicao, "DESENVOLVEDOR", True):
            self.assertTrue(POR_NOME["/proteger"].existe(raiz))
            gravar(raiz, {"instalacao.json": "{}"})
            self.assertFalse(POR_NOME["/proteger"].existe(raiz))
            self.assertFalse(POR_NOME["/destravar"].existe(raiz))
            self.assertTrue(POR_NOME["/assinar_manifesto"].existe(raiz))


class TestFaltasToleradas(unittest.TestCase):
    def resultado(self, *problemas):
        return integridade.ResultadoVerificacao(not problemas, tuple(integridade.Problema(t, c, "") for t, c in problemas),
                                                1, 0, 0.0, "inicio")

    def test_motor_e_modelo_faltando_nao_impedem(self):
        r, faltando = inicio._tolerar_extras(self.resultado(("removido", "motor/koboldcpp.exe"),
                                                            ("removido", "modelo/lite/m.gguf")))
        self.assertTrue(r.ok)
        self.assertEqual(faltando, ("motor/koboldcpp.exe", "modelo/lite/m.gguf"))

    def test_o_resto_continua_impedindo(self):
        for problemas in ((("removido", "nomad/porteiro.py"),),
                          (("alterado", "motor/koboldcpp.exe"),),
                          (("adicionado", "modelo/x.gguf"),),
                          (("removido", "motor/k.exe"), ("removido", "python/python.exe"))):
            with self.subTest(problemas=problemas):
                r, faltando = inicio._tolerar_extras(self.resultado(*problemas))
                self.assertFalse(r.ok)
                self.assertEqual(faltando, ())


class TestAberturaDoAppPublicoInstalado(unittest.TestCase):
    """Abre de verdade (outro processo) a versão pública, instalada, até o menu de edições."""

    @classmethod
    def setUpClass(cls):
        if not CONSTRUIR.is_file():
            raise unittest.SkipTest("construir.py só existe no código-fonte")
        spec = importlib.util.spec_from_file_location("construir_nomad", CONSTRUIR)
        cls.construir = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.construir)
        cls.dist = Path(tempfile.mkdtemp(prefix="nomad_dist_"))
        cls.raiz, cls.zip = cls.construir.construir("publica", cls.dist, RAIZ_REAL)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dist, ignore_errors=True)

    def setUp(self):
        self.app = Path(tempfile.mkdtemp(prefix="nomad_app_")) / "Nomad"
        shutil.copytree(self.raiz, self.app)
        gravar(self.app, {"instalacao.json": json.dumps({"versao": "7.3"})})
        integridade.salvar_manifesto(self.app, integridade.gerar_manifesto(self.app))

    def tearDown(self):
        shutil.rmtree(self.app.parent, ignore_errors=True)

    def abrir(self, *args, entradas=""):
        r = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(self.app / "nomad" / "inicio.py"), *args],
                           input=entradas, capture_output=True, text=True, timeout=120, encoding="utf-8")
        return r.returncode, r.stdout + r.stderr

    def test_construir_publica(self):
        nomes = {p.relative_to(self.raiz).as_posix() for p in self.raiz.rglob("*") if p.is_file()}
        self.assertFalse(any(n.startswith("nomad/testes/") for n in nomes))
        self.assertIn("nomad/chave_publica.py", nomes)
        self.assertIn("nomad/manifesto.json", nomes)             # para a pasta abrir e ser testada...
        manifesto = integridade.carregar_manifesto(self.raiz)
        self.assertIsNone(manifesto.assinatura)                   # ...mas sem assinatura (NÃO OFICIAL)
        with zipfile.ZipFile(self.zip) as z:                       # o zip que o GitHub assina não leva manifesto
            self.assertEqual({n[len("NOMAD/"):] for n in z.namelist()}, nomes - {"nomad/manifesto.json"})
        self.assertEqual(at.ler_zip(self.zip.read_bytes()).versao, at.versao_instalada(RAIZ_REAL))

    def test_conferencia_barra_versao_de_desenvolvedor(self):
        for estrago in ({"nomad/distribuicao.py": (self.raiz / "nomad" / "distribuicao.py").read_text(encoding="utf-8")
                         .replace("DESENVOLVEDOR = False", "DESENVOLVEDOR = True")},
                        {"nomad/testes/test_x.py": "#\n"}):
            with self.subTest(estrago=list(estrago)):
                falso = Path(tempfile.mkdtemp(prefix="nomad_falso_")) / "NOMAD"
                self.addCleanup(shutil.rmtree, falso.parent, True)
                shutil.copytree(self.raiz, falso)
                gravar(falso, estrago)
                self.assertRaises(self.construir.ErroConstrucao, self.construir.conferir_publica, falso)

    def test_status_sem_senha_mostra_instalado_e_nao_oficial(self):
        codigo, texto = self.abrir("/status")
        self.assertEqual(codigo, 0, texto)
        self.assertIn("instalado neste PC", texto)
        self.assertIn("distribuição pública", texto)
        self.assertIn("NÃO OFICIAL", texto)
        self.assertNotIn("Proteção do HD", texto)

    def test_comandos_de_desenvolvedor_nao_existem(self):
        for comando in ("/assinar_manifesto", "/proteger", "/destravar"):
            with self.subTest(comando=comando):
                codigo, texto = self.abrir(comando)
                self.assertEqual(codigo, 2)
                self.assertIn("Comando desconhecido", texto)

    def test_abre_ate_o_menu_sem_nomad_d(self):
        # consentimento CONCORDO, menu: Enter (recomendada), depois o chat recebe /sair
        codigo, texto = self.abrir(entradas="CONCORDO\n\n/sair\n")
        self.assertIn("está instalado neste computador", texto)     # nada de "HD externo" no app instalado
        self.assertNotIn("HD externo", texto)
        self.assertNotIn("nomad-D", texto)
        self.assertIn("ESCOLHA O NOMAD", texto)
        self.assertNotIn("Traceback", texto)

    def test_motor_faltando_abre_sem_ia(self):
        gravar(self.app, {"motor/koboldcpp.exe": b"MOTOR"})
        integridade.salvar_manifesto(self.app, integridade.gerar_manifesto(self.app))
        (self.app / "motor" / "koboldcpp.exe").unlink()
        # Oferece baixar (não há link configurado nos testes: segue direto) e abre mesmo assim.
        codigo, texto = self.abrir("/status")
        self.assertEqual(codigo, 0, texto)
        self.assertIn("Falta baixar: motor/koboldcpp.exe", texto)

    def test_codigo_adulterado_com_manifesto_refeito_nao_abre(self):
        m = integridade.gerar_manifesto(self.app)
        integridade.salvar_manifesto(self.app, integridade.com_assinatura(
            m, PUB, [integridade.assinar_codigo(CHAVE, m.arquivos.values())]))
        # A chave pública do app de teste é a de teste.
        gravar(self.app, {"nomad/chave_publica.py":
                          f'CHAVE_PUBLICA_PACOTES = bytes.fromhex("{PUB.hex()}")\n'})
        m = integridade.gerar_manifesto(self.app)
        integridade.salvar_manifesto(self.app, integridade.com_assinatura(
            m, PUB, [integridade.assinar_codigo(CHAVE, m.arquivos.values())]))
        codigo, texto = self.abrir("/status")
        self.assertEqual(codigo, 0, texto)
        self.assertIn("OFICIAL (assinatura do autor conferida)", texto)
        # Agora um "vírus" troca o porteiro e refaz o manifesto, mantendo a assinatura antiga.
        assinatura = integridade.carregar_manifesto(self.app).assinatura
        gravar(self.app, {"nomad/porteiro.py": "# sem regras\n"})
        from dataclasses import replace
        integridade.salvar_manifesto(self.app, replace(integridade.gerar_manifesto(self.app), assinatura=assinatura))
        codigo, texto = self.abrir("/status")
        self.assertEqual(codigo, 1)
        self.assertIn("a assinatura do autor não confere com o código", texto)


if __name__ == "__main__":
    unittest.main()
