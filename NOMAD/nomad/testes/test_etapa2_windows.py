"""
Testes da Etapa 2 contra o Windows REAL (só rodam no Windows).

Testam as permissões NTFS numa pasta TEMPORÁRIA (nunca no Nomad de verdade):
aplicam a proteção, conferem que ninguém consegue gravar nas pastas do Nomad
(nem você, só o dono pode reverter), que pcs/ continua gravável, e removem
a proteção no fim.
"""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

NO_WINDOWS = os.name == "nt"


def _junction(link: Path, alvo: Path) -> None:
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(alvo)], capture_output=True, text=True)
    if r.returncode != 0:
        raise unittest.SkipTest(f"não foi possível criar junction: {r.stdout} {r.stderr}")


def _apagar(p: Path) -> None:
    def tirar_somente_leitura(funcao, caminho, _erro):
        os.chmod(caminho, stat.S_IWRITE)
        funcao(caminho)
    if sys.version_info >= (3, 12):
        shutil.rmtree(p, onexc=tirar_somente_leitura)
    else:
        shutil.rmtree(p, onerror=tirar_somente_leitura)


@unittest.skipUnless(NO_WINDOWS, "testes reais só rodam no Windows")
class TestEtapa2Windows(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="nomad_etapa2_"))
        for rel in ("nomad/__init__.py", "nomad/porteiro.py", "python/python312.dll", "iniciar_nomad.bat"):
            p = self.raiz / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x")
        (self.raiz / "pcs").mkdir()

    def tearDown(self):
        from nomad import protecao_hd
        try:
            protecao_hd.remover_protecao(self.raiz, lambda _t: None)
        except Exception:  # noqa: BLE001
            pass
        _apagar(self.raiz)

    def test_machine_guid(self):
        from nomad.identificacao import ler_machine_guid
        self.assertIsNotNone(ler_machine_guid(), "MachineGuid não encontrado no registro")

    def test_sistema_de_arquivos(self):
        from nomad.protecao_hd import esta_no_disco_do_sistema, sistema_de_arquivos
        self.assertEqual(sistema_de_arquivos(self.raiz), "NTFS")
        self.assertTrue(esta_no_disco_do_sistema(self.raiz))

    def test_recusa_proteger_no_disco_do_sistema_por_padrao(self):
        from nomad.protecao_hd import ErroProtecao, aplicar_protecao
        self.assertRaises(ErroProtecao, aplicar_protecao, self.raiz, lambda _t: None)

    def test_proteger_e_destravar(self):
        from nomad.protecao_hd import aplicar_protecao, detalhes_protecao, estado_protecao, remover_protecao
        self.assertEqual(estado_protecao(self.raiz), "inativa")
        mensagens = []
        self.assertTrue(aplicar_protecao(self.raiz, mensagens.append, permitir_disco_do_sistema=True), mensagens)
        self.assertEqual(estado_protecao(self.raiz), "ativa", detalhes_protecao(self.raiz))

        with self.assertRaises(PermissionError):
            (self.raiz / "nomad" / "plantado.py").write_text("x")
        with self.assertRaises(PermissionError):
            (self.raiz / "nomad" / "porteiro.py").write_text("hackeado")
        with self.assertRaises(PermissionError):
            (self.raiz / "autorun.inf").write_text("x")
        with self.assertRaises(PermissionError):
            (self.raiz / "nomad" / "porteiro.py").unlink()
        self.assertEqual((self.raiz / "nomad" / "porteiro.py").read_text(), "x")      # leitura continua ok
        (self.raiz / "pcs" / "log.jsonl").write_text("ok")                             # pcs/ é gravável
        (self.raiz / "quarentena" / "item.nomad_q").write_text("ok")                   # criada pela proteção

        self.assertTrue(remover_protecao(self.raiz, mensagens.append), mensagens)
        self.assertEqual(estado_protecao(self.raiz), "inativa")
        (self.raiz / "nomad" / "porteiro.py").write_text("atualizado")
        (self.raiz / "nomad" / "novo.py").write_text("x")

    def test_integridade_denuncia_junction(self):
        from nomad import integridade as ig
        ig.salvar_manifesto(self.raiz, ig.gerar_manifesto(self.raiz))
        alvo = Path(tempfile.mkdtemp())
        try:
            _junction(self.raiz / "nomad" / "atalho", alvo)
            r = ig.verificar(self.raiz, ig.carregar_manifesto(self.raiz))
            self.assertIn(("link", "nomad/atalho"), {(p.tipo, p.caminho) for p in r.problemas})
        finally:
            os.rmdir(self.raiz / "nomad" / "atalho")
            os.rmdir(alvo)

    def test_pasta_do_pc_trocada_por_junction(self):
        from nomad.identificacao import ErroIdentificacao, calcular_id, identificar_pc
        alvo = Path(tempfile.mkdtemp())
        guid = "11111111-2222-3333-4444-555555555555"
        try:
            _junction(self.raiz / "pcs" / calcular_id(guid), alvo)
            self.assertRaises(ErroIdentificacao, identificar_pc, self.raiz / "pcs", guid)
        finally:
            os.rmdir(self.raiz / "pcs" / calcular_id(guid))
            os.rmdir(alvo)

    def test_bloqueio_de_autorun(self):
        from nomad.protecao_hd import FILE_ATTRIBUTE_HIDDEN, criar_bloqueio_autorun
        criar_bloqueio_autorun(self.raiz)
        alvo = self.raiz / "autorun.inf"
        self.assertTrue(alvo.is_dir())
        self.assertTrue(os.stat(alvo).st_file_attributes & FILE_ATTRIBUTE_HIDDEN)
        self.assertIn("já existe", criar_bloqueio_autorun(self.raiz))
