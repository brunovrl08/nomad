"""Etapa 7.0: processos, sinais, mineradoras e ransomware (rodam em qualquer sistema, com um coletor falso)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from nomad.catalogo import CATALOGO, Nivel
from nomad.ferramentas import ErroFerramenta, mineradoras, processos, ransomware
from nomad.ferramentas.coleta import (Amostra, Assinatura, Conexao, Processo, SEM_VERIFICACAO,
                                      interpretar_saida_powershell)
from nomad.ferramentas.sinais import classificar, nome_imitado, sinais_do_processo

WIN = "C:\\Windows"
MS = Assinatura("valida", "Microsoft Windows", True)
GOOGLE = Assinatura("valida", "Google LLC")
SEM = Assinatura("sem_assinatura")


def proc(pid, nome, exe, cpu=0.0, ram=50.0, gpu=0.0, ppid=1, cmd=None, conexoes=(), assinatura=SEM_VERIFICACAO,
         escrita=0.0):
    return Processo(pid, nome, exe, ppid, 1_700_000_000.0, tuple(cmd) if cmd is not None else (exe or nome,),
                    cpu, ram, gpu, escrita, tuple(conexoes), assinatura)


def amostra(*procs, ocioso=5.0, avisos=()):
    return Amostra(list(procs), 1.0, 8, sum(p.cpu for p in procs), 16384, 40.0, ocioso, True, True, list(avisos))


class ColetorFalso:
    pasta_windows = WIN

    def __init__(self, *procs, ocioso=5.0, avisos=()):
        self.a = amostra(*procs, ocioso=ocioso, avisos=avisos)
        self.pedidos = []

    def amostrar(self, segundos=1.0, assinaturas=True, gpu=True):
        self.pedidos.append(segundos)
        return self.a


BASE = [
    proc(1, "wininit.exe", WIN + "\\System32\\wininit.exe", assinatura=MS, ppid=0),
    proc(10, "explorer.exe", WIN + "\\explorer.exe", cpu=2, ram=200, assinatura=MS),
    proc(20, "chrome.exe", "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe", cpu=4, ram=900,
         assinatura=GOOGLE, ppid=10),
    proc(30, "svchost.exe", WIN + "\\System32\\svchost.exe", cpu=1, assinatura=MS),
]


def codigos(p, *outros, ocioso=5.0):
    a = amostra(*BASE, p, *outros, ocioso=ocioso)
    return {s.codigo for s in sinais_do_processo(p, a, WIN)}


class TestSinais(unittest.TestCase):
    def test_disfarce_em_appdata(self):
        p = proc(100, "svch0st.exe", "C:\\Users\\Ana\\AppData\\Roaming\\svch0st.exe", assinatura=SEM)
        c = codigos(p)
        self.assertIn("nome_imitando", c)
        self.assertIn("sem_assinatura_pasta_usuario", c)

    def test_nome_do_windows_fora_do_lugar(self):
        p = proc(101, "svchost.exe", "C:\\Users\\Ana\\Downloads\\svchost.exe", assinatura=SEM)
        self.assertIn("nome_do_windows_fora_do_lugar", codigos(p))
        self.assertNotIn("nome_do_windows_fora_do_lugar", codigos(BASE[3]))

    def test_programa_normal_nao_e_suspeito(self):
        p = proc(102, "chrome.exe", "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe", cpu=60,
                 assinatura=GOOGLE)
        a = amostra(p)
        self.assertIsNone(classificar(sinais_do_processo(p, a, WIN)))      # só "CPU alta": um sinal fraco

    def test_microsoft_com_cpu_alta_nao_gera_sinal(self):
        p = proc(103, "MsMpEng.exe", "C:\\ProgramData\\Microsoft\\Windows Defender\\Platform\\MsMpEng.exe",
                 cpu=80, assinatura=MS)
        self.assertEqual(codigos(p), set())

    def test_powershell_codificado_aberto_pelo_word(self):
        word = proc(200, "WINWORD.EXE", "C:\\Program Files\\Microsoft Office\\root\\Office16\\WINWORD.EXE",
                    assinatura=MS)
        ps = proc(201, "powershell.exe", WIN + "\\System32\\WindowsPowerShell\\v1.0\\powershell.exe", ppid=200,
                  cmd=["powershell.exe", "-nop", "-w", "hidden", "-enc", "SQBFAFgAIAAoAE4AZQB3AC0ATwBiAGoAZQBjAHQAIAA="],
                  assinatura=MS)
        c = codigos(ps, word)
        self.assertIn("comando_ofuscado", c)
        self.assertIn("aberto_pelo_office", c)

    def test_apagar_copias_de_seguranca(self):
        p = proc(300, "vssadmin.exe", WIN + "\\System32\\vssadmin.exe", assinatura=MS,
                 cmd=["vssadmin.exe", "Delete", "Shadows", "/All", "/Quiet"])
        self.assertIn("apaga_copias_de_seguranca", codigos(p))

    def test_mineracao(self):
        p = proc(400, "xmrig.exe", "C:\\Users\\Ana\\AppData\\Local\\Temp\\xmrig.exe", cpu=95, assinatura=SEM,
                 cmd=["xmrig.exe", "-o", "stratum+tcp://pool.supportxmr.com:3333", "--donate-level", "1"],
                 conexoes=[Conexao("203.0.113.5", 3333, 50000, "ESTABLISHED")])
        c = codigos(p, ocioso=600)
        self.assertTrue({"minerador_conhecido", "comando_de_mineracao", "porta_mineracao", "cpu_alta_ocioso"} <= c)

    def test_nomes_imitados(self):
        for falso, original in [("svch0st.exe", "svchost.exe"), ("scvhost.exe", "svchost.exe"),
                                ("lsas.exe", "lsass.exe"), ("expl0rer.exe", "explorer.exe")]:
            self.assertEqual(nome_imitado(falso), original, falso)
        for legitimo in ["chrome.exe", "svchost.exe", "iexplore.exe", "taskhost.exe", "dllhst3g.exe",
                         "searchapp.exe", "discord.exe", "koboldcpp.exe", "python.exe"]:
            self.assertIsNone(nome_imitado(legitimo), legitimo)


class TestProcessos(unittest.TestCase):
    def setUp(self):
        self.suspeito = proc(500, "svch0st.exe", "C:\\Users\\Ana\\AppData\\Roaming\\svch0st.exe", cpu=0.1,
                             ram=10, assinatura=SEM)
        self.c = ColetorFalso(*BASE, self.suspeito, avisos=["as assinaturas digitais não puderam ser verificadas"])

    def test_listar_marca_suspeitos_mesmo_fora_do_limite(self):
        texto = processos.listar(self.c, "cpu", 2)
        self.assertIn("chrome.exe", texto)
        self.assertIn("[SUSPEITO]", texto)                     # o suspeito tem CPU baixa, mas aparece no fim
        self.assertIn("svch0st.exe", texto)
        self.assertIn("Aviso: as assinaturas", texto)

    def test_filtro_e_ordem(self):
        texto = processos.listar(self.c, "memoria", 10, "chrome")
        self.assertIn("chrome.exe", texto)
        self.assertNotIn("explorer.exe", texto)

    def test_processos_do_nomad_marcados_e_sem_sinais(self):
        from dataclasses import replace
        motor = replace(proc(650, "koboldcpp.exe", "E:\\NOMAD\\motor\\koboldcpp.exe", cpu=90, gpu=95,
                             assinatura=SEM), do_nomad=True)
        texto = processos.listar(ColetorFalso(*BASE, motor))
        self.assertIn("koboldcpp.exe (o próprio Nomad)", texto)
        self.assertNotIn("[SUSPEITO]", texto)
        self.assertNotIn("[ATENÇÃO]", texto)

    def test_nome_malicioso_nao_controla_o_terminal(self):
        c = ColetorFalso(proc(600, "a\x1b[2Jb\u202eexe.txt", "C:\\x\\a.exe", cpu=50))
        texto = processos.listar(c)
        self.assertNotIn("\x1b", texto)
        self.assertNotIn("\u202e", texto)

    def test_detalhes(self):
        pasta = Path(tempfile.mkdtemp(prefix="nomad_proc_"))
        self.addCleanup(shutil.rmtree, pasta, True)
        exe = pasta / "x.exe"
        exe.write_bytes(b"MZ teste")
        p = proc(700, "x.exe", str(exe), ppid=20, cmd=["x.exe", "--algo", "rx/0"],
                 conexoes=[Conexao("198.51.100.7", 14444, 51000, "ESTABLISHED"), Conexao("", 0, 8080, "LISTEN")])
        texto = processos.detalhes(ColetorFalso(*BASE, p), 700)
        self.assertIn("SHA-256: ", texto)
        self.assertIn("chrome.exe (PID 20) ← explorer.exe (PID 10)", texto)
        self.assertIn("198.51.100.7:14444", texto)
        self.assertIn("8080", texto)
        self.assertIn("pool de mineração", texto)
        self.assertRaises(ErroFerramenta, processos.detalhes, ColetorFalso(*BASE), 999)

    def test_encerrar_de_verdade(self):
        filho = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(lambda: filho.poll() is None and filho.kill())
        texto = processos.encerrar(filho.pid)
        self.assertIn("encerrado", texto)
        self.assertIsNotNone(filho.wait(10))
        self.assertRaises(ErroFerramenta, processos.encerrar, filho.pid)


class TestMineradoras(unittest.TestCase):
    def test_provavel_mineradora(self):
        m = proc(800, "xmrig.exe", "C:\\Users\\Ana\\AppData\\Local\\Temp\\xmrig.exe", cpu=90, assinatura=SEM,
                 conexoes=[Conexao("203.0.113.5", 3333, 50000, "ESTABLISHED")])
        c = ColetorFalso(*BASE, m, ocioso=900)
        texto = mineradoras.verificar(c, 5)
        self.assertIn("[PROVÁVEL MINERADORA]", texto)
        self.assertIn("com o PC parado", texto)
        self.assertEqual(c.pedidos, [5.0])
        self.assertNotIn("confirmad", texto.split("não confirmação")[0])

    def test_jogo_sem_assinatura_e_so_atencao(self):
        jogo = proc(801, "jogo.exe", "D:\\Jogos\\jogo.exe", cpu=70, gpu=95, assinatura=SEM)
        texto = mineradoras.verificar(ColetorFalso(*BASE, jogo), 3)
        self.assertIn("[ATENÇÃO]", texto)
        self.assertNotIn("SUSPEITO", texto)

    def test_nada_encontrado(self):
        texto = mineradoras.verificar(ColetorFalso(*BASE, ocioso=1.0))
        self.assertIn("Nenhum sinal de mineradora", texto)
        self.assertIn("não mexa no mouse", texto)


class TestRansomware(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(tempfile.mkdtemp(prefix="nomad_rw_"))
        self.addCleanup(shutil.rmtree, self.pasta, True)

    def pastas(self):
        return {"Documentos": str(self.pasta / "Documentos"), "Imagens": str(self.pasta / "Imagens")}

    def test_ataque_em_andamento(self):
        docs, imgs = self.pasta / "Documentos", self.pasta / "Imagens"
        for d in (docs, imgs):
            d.mkdir()
            (d / "HOW_TO_DECRYPT_FILES.txt").write_text("pague", encoding="utf-8")
        for i in range(350):
            (docs / f"relatorio{i}.docx.wxyz").write_bytes(os.urandom(64))
        for i in range(30):
            (imgs / f"foto{i}.jpg").write_bytes(os.urandom(64))           # .jpg sem o começo de JPEG
        texto = ransomware.verificar(None, self.pastas(), 24)
        self.assertIn("SINAIS FORTES DE RANSOMWARE", texto)
        self.assertIn("rajada de modificações", texto)
        self.assertIn(".wxyz", texto)
        self.assertIn("conteúdo embaralhado", texto)
        self.assertIn("bilhete de resgate", texto)

    def test_pasta_normal(self):
        docs = self.pasta / "Documentos"
        docs.mkdir()
        for i in range(20):
            sub = docs / f"programa{i}"
            sub.mkdir()
            (sub / "readme.txt").write_text("instruções", encoding="utf-8")          # comum, não é bilhete
            (sub / "foto.jpg").write_bytes(b"\xff\xd8\xff\xe0" + os.urandom(60))
        texto = ransomware.verificar(None, self.pastas(), 24)
        self.assertIn("Nenhum sinal de ransomware", texto)

    def test_arquivos_antigos_nao_contam(self):
        docs = self.pasta / "Documentos"
        docs.mkdir()
        antigo = time.time() - 10 * 86400
        for i in range(400):
            f = docs / f"a{i}.docx.wxyz"
            f.write_bytes(b"x")
            os.utime(f, (antigo, antigo))
        texto = ransomware.verificar(None, self.pastas(), 24)
        self.assertIn("0 modificados", texto)

    def test_processo_apagando_copias(self):
        p = proc(900, "vssadmin.exe", WIN + "\\System32\\vssadmin.exe", assinatura=MS,
                 cmd=["vssadmin", "delete", "shadows", "/all"])
        texto = ransomware.verificar(ColetorFalso(*BASE, p), self.pastas(), 1)
        self.assertIn("SINAIS FORTES", texto)
        self.assertIn("vssadmin.exe", texto)

    def test_pasta_escolhida(self):
        from nomad.ferramentas import Contexto, criar_executores
        dados = self.pasta / "HD de dados"
        dados.mkdir()
        (dados / "_readme.txt").write_text("pague", encoding="utf-8")
        ctx = Contexto(None, None, self.pasta, None, None, {"Documentos": str(self.pasta / "nada")})
        texto = criar_executores(ctx)["ransomware.verificar"]({"pasta": str(dados)})
        self.assertIn("bilhete de resgate", texto)
        self.assertIn("HD de dados", texto)

    def test_limite_de_tempo_avisa(self):
        docs = self.pasta / "Documentos"
        docs.mkdir()
        for i in range(50):
            (docs / f"{i}.txt").write_text("x")
        v = ransomware.varrer([str(docs)], 0, max_entradas=10)
        self.assertFalse(v.completa)


class TestColeta(unittest.TestCase):
    def test_saida_do_powershell(self):
        texto = json.dumps({"assinaturas": {"caminho": "C:\\A.exe", "status": "Valid", "assinante": "Ana Ltda",
                                            "so": False},
                            "gpu": {"123": 87.5, "x": 1}, "gpu_ok": True})
        sigs, gpu = interpretar_saida_powershell(texto)
        self.assertEqual(sigs["c:\\a.exe"], Assinatura("valida", "Ana Ltda", False))
        self.assertEqual(gpu, {123: 87.5})
        sigs, gpu = interpretar_saida_powershell('{"assinaturas": [{"caminho": "C:\\\\b.exe", "status": "NotSigned"},'
                                                 ' {"caminho": "C:\\\\c.exe", "status": "HashMismatch"}],'
                                                 ' "gpu_ok": false}')
        self.assertEqual(sigs["c:\\b.exe"].status, "sem_assinatura")
        self.assertEqual(sigs["c:\\c.exe"].status, "invalida")
        self.assertIsNone(gpu)
        self.assertEqual(interpretar_saida_powershell("lixo"), ({}, None))

    def test_coletor_real(self):
        try:
            from nomad.ferramentas.coleta import ColetorPsutil
            c = ColetorPsutil(Path(tempfile.gettempdir()) / "nomad_teste_coleta")
        except ImportError:
            self.skipTest("psutil indisponível")
        a = c.amostrar(0.5, assinaturas=False, gpu=False)
        eu = a.por_pid().get(os.getpid())
        self.assertIsNotNone(eu)
        self.assertGreater(eu.ram_mb, 0)
        self.assertTrue(all(p.cpu >= 0 for p in a.processos))


class TestBibliotecaJunto(unittest.TestCase):
    def test_psutil_vai_junto_com_o_nomad(self):
        libs = Path(__file__).resolve().parent.parent / "_libs" / "psutil"
        self.assertTrue((libs / "__init__.py").is_file())
        self.assertTrue((libs / "_psutil_windows.pyd").is_file())
        self.assertFalse((libs / "tests").exists())

    @unittest.skipUnless(os.name == "nt", "só no Windows")
    def test_psutil_carrega_no_windows(self):
        import psutil
        self.assertGreater(len(psutil.pids()), 5)


@unittest.skipUnless(os.name == "nt", "só no Windows")
class TestPowerShellWindows(unittest.TestCase):
    def test_ambiente_sem_psmodulepath_herdado(self):
        from unittest import mock
        from nomad.ferramentas.coleta import ambiente_powershell
        with mock.patch.dict(os.environ, {"PSModulePath": r"C:\Program Files\PowerShell\7\Modules"}):
            amb = ambiente_powershell({"NOMAD_ENTRADA": "x.json"})
        self.assertNotIn("psmodulepath", {k.casefold() for k in amb})
        self.assertEqual(amb["NOMAD_ENTRADA"], "x.json")

    def test_assinatura_e_gpu_de_verdade(self):
        from nomad.ferramentas.coleta import _PowerShell, _pasta_windows
        pasta = Path(tempfile.mkdtemp(prefix="nomad_ps_"))
        self.addCleanup(shutil.rmtree, pasta, True)
        notepad = os.path.join(_pasta_windows(), "System32", "notepad.exe")
        estranho = pasta / "nome com 'aspas' e $(dolar).exe"          # não pode virar código no PowerShell
        estranho.write_bytes(b"MZ nada")
        sigs, gpu = _PowerShell(pasta).rodar([notepad, str(estranho)], 1.0)
        self.assertEqual(sigs[notepad.casefold()].status, "valida")
        self.assertTrue(sigs[notepad.casefold()].microsoft)
        self.assertIn(sigs[str(estranho).casefold()].status, ("sem_assinatura", "nao_verificada"))
        self.assertEqual([x for x in pasta.iterdir() if x.suffix == ".json"], [])     # arquivo de entrada apagado

    def test_coletor_completo(self):
        from nomad.ferramentas.coleta import ColetorPsutil
        pasta = Path(tempfile.mkdtemp(prefix="nomad_ps_"))
        self.addCleanup(shutil.rmtree, pasta, True)
        a = ColetorPsutil(pasta).amostrar(1.0)
        explorer = [p for p in a.processos if p.nome.casefold() == "explorer.exe"]
        self.assertTrue(explorer)
        self.assertEqual(explorer[0].assinatura.status, "valida")
        self.assertIsNotNone(a.ocioso_s)


class TestCatalogoEPrompt(unittest.TestCase):
    def test_acoes_novas(self):
        for nome in ("processos.listar", "processos.detalhes", "mineradoras.verificar", "ransomware.verificar"):
            self.assertIn(nome, CATALOGO)
        self.assertFalse(CATALOGO["processos.encerrar"].reversivel)

    def test_porteiro(self):
        from nomad.porteiro import Porteiro
        from nomad.regras import Regras
        from nomad.testes.simulado import SistemaSimulado, processos_padrao
        port = Porteiro(SistemaSimulado(), processos_padrao(), Regras())
        d = port.avaliar({"ferramenta": "processos", "acao": "detalhes", "argumentos": {"pid": 4}})
        self.assertTrue(d.valida)
        self.assertEqual(d.nivel, Nivel.LIVRE)                 # ver detalhes do PID 4 é só leitura
        d = port.avaliar({"ferramenta": "mineradoras", "acao": "verificar", "argumentos": {"segundos": 99}})
        self.assertFalse(d.valida)
        d = port.avaliar({"ferramenta": "processos", "acao": "listar", "argumentos": {"ordenar": "rede"}})
        self.assertFalse(d.valida)

    def test_prompt(self):
        from nomad import prompts
        for v in ("normal", "lite"):
            t = prompts.montar(v, "leigo", {}, False)
            self.assertIn("mineradoras.verificar", t)
            self.assertIn("ransomware.verificar", t)


if __name__ == "__main__":
    unittest.main()
