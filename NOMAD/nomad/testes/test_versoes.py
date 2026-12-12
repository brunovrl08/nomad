"""Testes da escolha de versão, do modelos.json, do compatibilidade.json e do desempenho (qualquer sistema)."""
import copy
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from nomad import compatibilidade as cp
from nomad import desempenho as ds
from nomad import versoes as vs

RAIZ_REAL = Path(__file__).resolve().parents[2]
CONFIG_REAL = json.loads((RAIZ_REAL / "nomad" / "modelos.json").read_text(encoding="utf-8"))
LIM = vs.Limites()


def hw(**kw):
    base = dict(windows_compativel=True, ram_total_gb=16.0, ram_livre_gb=10.0, vram_gb=6.0,
                gpu_nome="NVIDIA GeForce RTX 2060", nvidia=True, avx=True, avx2=True)
    base.update(kw)
    return vs.Hardware(**base)


class TestRecomendacao(unittest.TestCase):
    def r(self, **kw):
        return vs.recomendar(hw(**kw), LIM)

    def test_pc_de_referencia(self):
        r = self.r()
        self.assertEqual(r.versao, "normal")
        self.assertEqual(r.motor_tipo, "cuda")
        self.assertIn("RTX 2060 com 6 GB", r.motivos[0])
        self.assertIn("16 GB de RAM", r.motivos[0])
        self.assertFalse(r.aguenta_moe)

    def test_normal_so_pela_placa_ou_so_pela_ram(self):
        self.assertEqual(self.r(ram_total_gb=8.0).versao, "normal")
        self.assertEqual(self.r(vram_gb=None, gpu_nome=None, nvidia=False).versao, "normal")

    def test_tolerancias(self):
        self.assertEqual(self.r(vram_gb=None, nvidia=False, ram_total_gb=15.6).versao, "normal")
        self.assertEqual(self.r(vram_gb=5.8, ram_total_gb=8).versao, "normal")
        self.assertEqual(self.r(vram_gb=5.5, ram_total_gb=8).versao, "lite")

    def test_lite_e_emergencia(self):
        self.assertEqual(self.r(vram_gb=2.0, ram_total_gb=8.0).versao, "lite")
        self.assertEqual(self.r(vram_gb=None, nvidia=False, ram_total_gb=12.0).versao, "lite")
        e = self.r(vram_gb=None, nvidia=False, ram_total_gb=4.0)
        self.assertEqual(e.versao, "emergencia")
        self.assertIn("4 GB", e.motivos[0])

    def test_ram_nao_detectada_vira_lite(self):
        r = self.r(ram_total_gb=None, vram_gb=None, nvidia=False)
        self.assertEqual(r.versao, "lite")
        self.assertIn("não detectada", r.motivos[0])
        self.assertEqual(self.r(ram_total_gb=None).versao, "normal")   # a placa de 6 GB basta

    def test_sem_avx2_rebaixa_e_usa_motor_antigo(self):
        r = self.r(avx2=False)
        self.assertEqual((r.versao, r.motor_tipo), ("lite", "pc_antigo"))
        self.assertIn("sem AVX2", r.motivos[-1])
        r = self.r(avx=None, avx2=None)
        self.assertEqual((r.versao, r.motor_tipo), ("lite", "pc_antigo"))
        self.assertIn("não detectado", r.motivos[-1])

    def test_sem_avx_nenhum_motor(self):
        r = self.r(avx=False, avx2=False)
        self.assertEqual((r.versao, r.motor_tipo), ("emergencia", None))

    def test_motor_sem_nvidia(self):
        self.assertEqual(self.r(nvidia=False, gpu_nome="AMD Radeon RX 6600").motor_tipo, "sem_cuda")

    def test_moe_e_windows(self):
        self.assertTrue(self.r(ram_total_gb=32.0).aguenta_moe)
        self.assertTrue(self.r(ram_total_gb=31.7).aguenta_moe)
        self.assertEqual(self.r(windows_compativel=False).versao, "emergencia")

    def test_pouca_ram_livre_gera_alerta(self):
        self.assertTrue(self.r(ram_livre_gb=2.0).alertas)
        self.assertFalse(self.r(ram_livre_gb=8.0).alertas)


class TestConfig(unittest.TestCase):
    def test_modelos_json_do_projeto_e_valido(self):
        cfg = vs.config_de_dict(CONFIG_REAL)
        self.assertEqual(cfg.limites, vs.Limites())
        self.assertTrue(cfg.geral["normal"] and cfg.geral["lite"])

    def test_configs_invalidas(self):
        def com(mudar):
            d = copy.deepcopy(CONFIG_REAL)
            mudar(d)
            return d
        casos = {
            "caminho saindo": lambda d: d["versoes"]["lite"]["geral"][0].update(arquivo="modelo/../nomad/x.gguf"),
            "fora de modelo/": lambda d: d["versoes"]["lite"]["geral"][0].update(arquivo="python/x.gguf"),
            "absoluto": lambda d: d["versoes"]["lite"]["geral"][0].update(arquivo="C:/x.gguf"),
            "não é gguf": lambda d: d["versoes"]["lite"]["geral"][0].update(arquivo="modelo/lite/x.exe"),
            "motor fora": lambda d: d["motores"].update(cuda="python/python.exe"),
            "limite negativo": lambda d: d["limites"].update(lite_ram_minima_gb=-1),
            "limite texto": lambda d: d["limites"].update(lite_ram_minima_gb="8"),
            "limite faltando": lambda d: d["limites"].pop("moe_ram_minima_gb"),
            "lite > normal": lambda d: d["limites"].update(lite_ram_minima_gb=20),
            "lista vazia": lambda d: d["versoes"]["normal"].update(geral=[]),
            "campo extra": lambda d: d["versoes"]["lite"]["geral"][0].update(executar="x"),
            "versão": lambda d: d.update(versao=2),
        }
        for nome, mudar in casos.items():
            with self.subTest(caso=nome):
                self.assertRaises(vs.ErroConfig, vs.config_de_dict, com(mudar))


class TestEscolha(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="nomad_versao_"))
        self.cfg = vs.config_de_dict(CONFIG_REAL)

    def tearDown(self):
        shutil.rmtree(self.raiz, ignore_errors=True)

    def criar(self, *rels):
        for rel in rels:
            p = self.raiz / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")

    def escolher(self, forcada=None, **kw):
        return vs.escolher(self.raiz, hw(**kw), self.cfg, forcada)

    def test_tudo_presente(self):
        self.criar("motor/koboldcpp.exe", "modelo/normal/Qwen_Qwen3.5-9B-Q4_K_M.gguf", "modelo/lite/Qwen_Qwen3.5-4B-Q4_K_M.gguf")
        e = self.escolher()
        self.assertEqual(e.versao, "normal")
        self.assertEqual(e.motor, "motor/koboldcpp.exe")
        self.assertEqual(e.modelo_geral.nome, "Qwen3.5 9B")
        self.assertEqual(e.modelo_codigo, e.modelo_geral)      # sem coder dedicado: usa o geral
        self.assertFalse(e.avisos)

    def test_moe_so_com_ram(self):
        self.criar("motor/koboldcpp.exe", "modelo/normal/Qwen_Qwen3.5-9B-Q4_K_M.gguf",
                   "modelo/normal/Qwen3.6-35B-A3B-Q4_K_M.gguf", "modelo/normal/Qwen3-Coder-30B-A3B-Instruct-Q4_K_M.gguf")
        self.assertEqual(self.escolher().modelo_geral.nome, "Qwen3.5 9B")
        e = self.escolher(ram_total_gb=64.0)
        self.assertIn("35B-A3B", e.modelo_geral.nome)
        self.assertIn("Coder", e.modelo_codigo.nome)

    def test_sem_modelo_normal_desce_para_lite(self):
        self.criar("motor/koboldcpp.exe", "modelo/lite/Qwen_Qwen3.5-4B-Q4_K_M.gguf")
        e = self.escolher()
        self.assertEqual(e.versao, "lite")
        self.assertTrue(any("descendo" in a for a in e.avisos))

    def test_sem_modelo_nenhum_vira_emergencia(self):
        self.criar("motor/koboldcpp.exe")
        self.assertEqual(self.escolher().versao, "emergencia")

    def test_sem_motor_vira_emergencia(self):
        self.criar("modelo/normal/Qwen_Qwen3.5-9B-Q4_K_M.gguf")
        e = self.escolher()
        self.assertEqual(e.versao, "emergencia")
        self.assertTrue(any("motor" in a for a in e.avisos))

    def test_motor_certo_para_cada_pc(self):
        self.criar("motor/koboldcpp-oldpc.exe", "motor/koboldcpp-nocuda.exe", "modelo/lite/Qwen_Qwen3.5-4B-Q4_K_M.gguf")
        self.assertEqual(self.escolher(avx2=False).motor, "motor/koboldcpp-oldpc.exe")
        self.assertEqual(self.escolher(nvidia=False, vram_gb=None, ram_total_gb=8).motor, "motor/koboldcpp-nocuda.exe")

    def test_versao_forcada(self):
        self.criar("motor/koboldcpp.exe", "motor/koboldcpp-nocuda.exe",
                   "modelo/normal/Qwen_Qwen3.5-9B-Q4_K_M.gguf", "modelo/lite/Qwen_Qwen3.5-4B-Q4_K_M.gguf")
        self.assertEqual(self.escolher("lite").versao, "lite")
        self.assertEqual(self.escolher("emergencia").versao, "emergencia")
        e = self.escolher("normal", vram_gb=None, nvidia=False, ram_total_gb=8, gpu_nome=None)
        self.assertEqual(e.versao, "normal")
        self.assertTrue(any("acima da recomendada" in a for a in e.avisos))

    def test_link_no_lugar_do_modelo_nao_conta(self):
        if os.name == "nt":
            self.skipTest("symlink no Windows exige permissão especial")
        self.criar("motor/koboldcpp.exe", "fora.gguf")
        (self.raiz / "modelo" / "normal").mkdir(parents=True)
        os.symlink(self.raiz / "fora.gguf", self.raiz / "modelo/normal/Qwen_Qwen3.5-9B-Q4_K_M.gguf")
        self.assertEqual(self.escolher().versao, "emergencia")

    def test_preferencias(self):
        self.assertIsNone(vs.ler_versao_forcada(self.raiz))
        vs.gravar_versao_forcada(self.raiz, "lite")
        self.assertEqual(vs.ler_versao_forcada(self.raiz), "lite")
        vs.gravar_versao_forcada(self.raiz, "auto")
        self.assertIsNone(vs.ler_versao_forcada(self.raiz))
        self.assertRaises(ValueError, vs.gravar_versao_forcada, self.raiz, "turbo")
        (self.raiz / "preferencias.json").write_text('{"versao_forcada": "turbo"}', encoding="utf-8")
        self.assertIsNone(vs.ler_versao_forcada(self.raiz))

    def test_descer(self):
        self.assertEqual(vs.versao_abaixo("normal"), "lite")
        self.assertEqual(vs.versao_abaixo("lite"), "emergencia")
        self.assertIsNone(vs.versao_abaixo("emergencia"))


class TestCompatibilidadeJson(unittest.TestCase):
    EXEMPLO = {
        "versao_formato": 1, "gerado_em": "2026-11-04T15:36:02-03:00",
        "windows": {"compativel": True, "build": 26200},
        "ram": {"total_gb": 16.0, "livre_gb": 9.5},
        "cpu": {"avx": True, "avx2": True},
        "gpus": [
            {"nome": "AMD Radeon(TM) Graphics", "fabricante": "AMD", "vram_gb": 0.5, "dedicada": False},
            {"nome": "NVIDIA GeForce RTX 2060", "fabricante": "NVIDIA", "vram_gb": 6.0, "dedicada": True},
        ],
        "nao_detectado": [], "alertas": ["algo"],
    }

    def test_leitura(self):
        c = cp.compatibilidade_de_dict(self.EXEMPLO)
        self.assertEqual(c.hardware.vram_gb, 6.0)
        self.assertEqual(c.hardware.gpu_nome, "NVIDIA GeForce RTX 2060")
        self.assertTrue(c.hardware.nvidia)
        self.assertEqual(c.hardware.ram_total_gb, 16.0)
        self.assertIsNotNone(c.gerado_em)
        self.assertEqual(vs.recomendar(c.hardware, LIM).versao, "normal")

    def test_campos_adulterados_viram_nao_detectado(self):
        ruim = copy.deepcopy(self.EXEMPLO)
        ruim["ram"]["total_gb"] = "999999"
        ruim["cpu"]["avx2"] = "sim"
        ruim["gpus"][1]["vram_gb"] = -5
        ruim["windows"]["compativel"] = 1
        c = cp.compatibilidade_de_dict(ruim)
        self.assertIsNone(c.hardware.ram_total_gb)
        self.assertIsNone(c.hardware.avx2)
        self.assertIsNone(c.hardware.vram_gb)
        self.assertIsNone(c.hardware.windows_compativel)
        self.assertEqual(vs.recomendar(c.hardware, LIM).versao, "lite")

    def test_lixo_total(self):
        for lixo in (None, [], "x", 42, {"gpus": "x", "ram": []}):
            with self.subTest(lixo=lixo):
                c = cp.compatibilidade_de_dict(lixo)
                self.assertEqual(vs.recomendar(c.hardware, LIM).versao, "lite")

    def test_carregar_e_obter_sem_windows(self):
        pasta = Path(tempfile.mkdtemp())
        try:
            self.assertIsNone(cp.carregar(pasta))
            (pasta / cp.NOME_ARQUIVO).write_text(json.dumps(self.EXEMPLO), encoding="utf-8")
            self.assertEqual(cp.carregar(pasta).hardware.vram_gb, 6.0)
            (pasta / cp.NOME_ARQUIVO).write_text("{quebrado", encoding="utf-8")
            self.assertIsNone(cp.carregar(pasta))
            if os.name != "nt":
                c = cp.obter(pasta, pasta, "pc-0123456789abcdef", lambda _t: None)
                self.assertEqual(c.origem, "vazio")
        finally:
            shutil.rmtree(pasta, ignore_errors=True)


class TestDesempenho(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="nomad_desemp_"))
        (self.raiz / "modelo" / "lite").mkdir(parents=True)
        self.pc = self.raiz / "pcs" / "pc-1"
        self.pc.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.raiz, ignore_errors=True)

    def test_sem_arquivo_grande(self):
        d = ds.garantir(self.raiz, self.pc, lambda _t: None)
        self.assertIsNone(d["leitura_hd_nomad_mb_s"])
        self.assertIsNotNone(d["observacao"])
        self.assertGreater(d["hash_mb_s"], 0)

    def test_com_arquivo_grande_e_reaproveitamento(self):
        ds.garantir(self.raiz, self.pc, lambda _t: None)
        with open(self.raiz / "modelo" / "lite" / "m.gguf", "wb") as f:
            f.write(os.urandom(40 * 1024 * 1024))
        msgs = []
        d = ds.garantir(self.raiz, self.pc, msgs.append)
        self.assertGreater(d["leitura_hd_nomad_mb_s"], 0)
        self.assertTrue(msgs)
        msgs.clear()
        ds.garantir(self.raiz, self.pc, msgs.append)
        self.assertFalse(msgs)        # já medido: não mede de novo


if __name__ == "__main__":
    unittest.main()
