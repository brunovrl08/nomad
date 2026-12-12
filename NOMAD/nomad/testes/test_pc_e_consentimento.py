"""Testes da identificação do PC, do consentimento e das partes puras da proteção do HD."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from nomad.consentimento import pedir_consentimento
from nomad.identificacao import ErroIdentificacao, calcular_id, identificar_pc
from nomad.protecao_hd import analisar_itens_da_raiz, dacl_somente_leitura

GUID_A = "4c4c4544-0042-3510-8052-b4c04f4e3332"
GUID_B = "11111111-2222-3333-4444-555555555555"


class TestIdentificacao(unittest.TestCase):
    def setUp(self):
        self.pcs = Path(tempfile.mkdtemp(prefix="nomad_pcs_"))

    def tearDown(self):
        shutil.rmtree(self.pcs, ignore_errors=True)

    def test_id_estavel_e_anonimo(self):
        a = calcular_id(GUID_A)
        self.assertEqual(a, calcular_id(GUID_A))
        self.assertNotEqual(a, calcular_id(GUID_B))
        self.assertRegex(a, r"^pc-[0-9a-f]{16}$")
        self.assertNotIn(GUID_A.split("-")[0], a)

    def test_prepara_a_pasta(self):
        pc = identificar_pc(self.pcs, base_id=GUID_A)
        self.assertTrue(pc.primeira_vez)
        for sub in ("logs", "relatorios"):
            self.assertTrue((pc.pasta / sub).is_dir())
        info = json.loads((pc.pasta / "info.json").read_text(encoding="utf-8"))
        self.assertEqual(info["id"], pc.id)
        self.assertNotIn(GUID_A, json.dumps(info))      # o GUID bruto não é gravado
        de_novo = identificar_pc(self.pcs, base_id=GUID_A)
        self.assertFalse(de_novo.primeira_vez)
        self.assertEqual(de_novo.id, pc.id)

    def test_info_corrompido_e_reescrito(self):
        pc = identificar_pc(self.pcs, base_id=GUID_A)
        (pc.pasta / "info.json").write_text("{lixo", encoding="utf-8")
        identificar_pc(self.pcs, base_id=GUID_A)
        json.loads((pc.pasta / "info.json").read_text(encoding="utf-8"))

    @unittest.skipIf(os.name == "nt", "link no Windows é testado em test_etapa2_windows")
    def test_pasta_do_pc_trocada_por_link(self):
        alvo = Path(tempfile.mkdtemp())
        try:
            os.symlink(alvo, self.pcs / calcular_id(GUID_A))
            self.assertRaises(ErroIdentificacao, identificar_pc, self.pcs, GUID_A)
        finally:
            shutil.rmtree(alvo)


class TestConsentimento(unittest.TestCase):
    def setUp(self):
        self.pcs = Path(tempfile.mkdtemp(prefix="nomad_cons_"))
        self.pc = identificar_pc(self.pcs, base_id=GUID_A)

    def tearDown(self):
        shutil.rmtree(self.pcs, ignore_errors=True)

    def pedir(self, resposta):
        telas = []
        ok = pedir_consentimento(self.pc, lambda _p: resposta, telas.append)
        return ok, "\n".join(telas)

    def registros(self):
        linhas = (self.pc.pasta / "consentimentos.jsonl").read_text(encoding="utf-8").splitlines()
        return [json.loads(l) for l in linhas]

    def test_primeira_vez_exige_concordo(self):
        ok, tela = self.pedir("sim")
        self.assertFalse(ok)
        self.assertIn("AVISO DE ACESSO", tela)
        ok, _ = self.pedir("  concordo ")
        self.assertTrue(ok)
        self.assertEqual([r["aceitou"] for r in self.registros()], [False, True])

    def test_depois_basta_sim(self):
        self.pedir("CONCORDO")
        ok, tela = self.pedir("s")
        self.assertTrue(ok)
        self.assertNotIn("AVISO DE ACESSO", tela)
        ok, _ = self.pedir("n")
        self.assertFalse(ok)
        self.assertEqual(self.registros()[-1]["tipo"], "curto")

    def test_sem_teclado_e_recusa(self):
        def erro(_p):
            raise EOFError
        self.assertFalse(pedir_consentimento(self.pc, erro, lambda _t: None))

    def test_registro_com_lixo_nao_quebra(self):
        (self.pc.pasta / "consentimentos.jsonl").write_text("lixo\n{\"aceitou\": \"true\"}\n", encoding="utf-8")
        ok, tela = self.pedir("CONCORDO")
        self.assertTrue(ok)
        self.assertIn("AVISO DE ACESSO", tela)     # "true" em texto não conta como aceite


class TestProtecaoPura(unittest.TestCase):
    def test_dacl(self):
        self.assertTrue(dacl_somente_leitura("D:PAI(A;OICI;0x1200a9;;;WD)"))
        self.assertTrue(dacl_somente_leitura("O:S-1-5-21-1D:P(A;;FRFX;;;WD)"))
        self.assertTrue(dacl_somente_leitura("D:P(D;OICI;FA;;;AN)(A;OICI;0x1200A9;;;WD)"))
        self.assertFalse(dacl_somente_leitura("D:AI(A;OICI;0x1200a9;;;WD)"))         # herda da unidade
        self.assertFalse(dacl_somente_leitura("D:P(A;OICI;0x1301bf;;;WD)"))          # modificar
        self.assertFalse(dacl_somente_leitura("D:P(A;OICI;0x1200a9;;;WD)(A;;FA;;;BA)"))
        self.assertFalse(dacl_somente_leitura("D:P"))
        self.assertFalse(dacl_somente_leitura(""))

    def test_itens_da_raiz(self):
        oculto, sistema = 0x2, 0x4
        itens = [
            ("NOMAD", True, 0), ("System Volume Information", True, oculto | sistema),
            ("autorun.inf", True, oculto), ("Fotos.lnk", False, 0), ("setup.exe", False, 0),
            ("documento.pdf", False, 0), ("pasta_oculta", True, oculto), ("Fotos", True, oculto),
        ]
        alertas = {a.caminho: a for a in analisar_itens_da_raiz(itens, {"nomad"})}
        self.assertEqual(alertas["Fotos.lnk"].gravidade, "alta")
        self.assertEqual(alertas["setup.exe"].gravidade, "alta")
        self.assertEqual(alertas["pasta_oculta"].gravidade, "media")
        for ok in ("NOMAD", "System Volume Information", "autorun.inf", "documento.pdf"):
            self.assertNotIn(ok, alertas)
        arquivo_autorun = analisar_itens_da_raiz([("AUTORUN.INF", False, 0)], set())
        self.assertEqual(arquivo_autorun[0].gravidade, "alta")


if __name__ == "__main__":
    unittest.main()
