"""
Testes da Etapa 3 contra o Windows REAL (só rodam no Windows).

Rodam o verificar_pc.bat de verdade numa cópia temporária (ele só lê o PC
e grava o resultado na pasta da cópia) e conferem que o Python e o
PowerShell calculam o mesmo ID de PC.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

NO_WINDOWS = os.name == "nt"
RAIZ = Path(__file__).resolve().parents[2]


@unittest.skipUnless(NO_WINDOWS, "testes reais só rodam no Windows")
class TestVerificadorReal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.copia = Path(tempfile.mkdtemp(prefix="nomad_verif_"))
        (cls.copia / "nomad").mkdir()
        shutil.copy2(RAIZ / "verificar_pc.bat", cls.copia / "verificar_pc.bat")
        shutil.copy2(RAIZ / "nomad" / "modelos.json", cls.copia / "nomad" / "modelos.json")
        ambiente = {k: v for k, v in os.environ.items() if k != "NOMAD_ID_PC"}
        cls.execucao = subprocess.run(
            ["cmd.exe", "/d", "/c", str(cls.copia / "verificar_pc.bat"), "/silencioso"],
            cwd=str(cls.copia), env=ambiente, capture_output=True, timeout=120)
        jsons = list((cls.copia / "pcs").glob("*/compatibilidade.json"))
        cls.dados = json.loads(jsons[0].read_text(encoding="utf-8")) if jsons else None
        cls.pasta = jsons[0].parent if jsons else None

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.copia, ignore_errors=True)

    def test_rodou_e_gravou(self):
        saida = (self.execucao.stdout + self.execucao.stderr).decode("utf-8", errors="replace")
        self.assertEqual(self.execucao.returncode, 0, saida)
        self.assertIsNotNone(self.dados, "compatibilidade.json não foi gerado")

    def test_mesmo_id_que_o_python(self):
        from nomad.identificacao import calcular_id, ler_machine_guid
        guid = ler_machine_guid()
        if guid is None:
            self.skipTest("sem MachineGuid")
        self.assertEqual(self.pasta.name, calcular_id(guid))
        self.assertEqual(self.dados["id_pc"], calcular_id(guid))

    def test_dados_basicos(self):
        d = self.dados
        self.assertTrue(d["windows"]["compativel"])
        self.assertGreater(d["ram"]["total_gb"], 1)
        self.assertIn(d["recomendacao"]["versao"], ("normal", "lite", "emergencia"))
        self.assertIsInstance(d["cpu"]["avx2"], bool, "AVX2 não detectado pelo PowerShell")
        self.assertTrue(d["gpus"], "nenhuma placa de vídeo listada")

    def test_python_concorda_com_o_powershell(self):
        from nomad import compatibilidade, versoes
        avx, avx2 = compatibilidade.detectar_avx()
        self.assertEqual(avx2, self.dados["cpu"]["avx2"])
        c = compatibilidade.compatibilidade_de_dict(self.dados)
        rec = versoes.recomendar(c.hardware, versoes.Limites())
        self.assertEqual(rec.versao, self.dados["recomendacao"]["versao"])
        self.assertEqual(rec.motor_tipo, self.dados["recomendacao"]["motor"])

    def test_nao_gravou_nada_fora_da_pasta(self):
        arquivos = sorted(p.relative_to(self.copia).as_posix() for p in self.copia.rglob("*") if p.is_file())
        self.assertEqual(arquivos, ["nomad/modelos.json", f"pcs/{self.pasta.name}/compatibilidade.json",
                                    "verificar_pc.bat"])


@unittest.skipUnless(NO_WINDOWS, "testes reais só rodam no Windows")
class TestLeituraSemCache(unittest.TestCase):
    def test_mede_um_arquivo(self):
        from nomad.desempenho import medir_leitura
        pasta = Path(tempfile.mkdtemp())
        try:
            arq = pasta / "teste.bin"
            arq.write_bytes(os.urandom(48 * 1024 * 1024))
            velocidade = medir_leitura(arq)
            self.assertIsNotNone(velocidade)
            self.assertGreater(velocidade, 1)
        finally:
            shutil.rmtree(pasta, ignore_errors=True)
