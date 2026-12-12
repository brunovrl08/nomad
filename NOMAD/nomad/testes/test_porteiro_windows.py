"""
Testes do porteiro contra o Windows REAL (só rodam no Windows).

Criam, numa pasta temporária, junctions, symlinks, hardlinks e unidades
'subst' apontando para pastas do sistema, e conferem que o porteiro não se
deixa enganar. NADA do sistema é alterado: o porteiro só classifica. A limpeza
no fim remove apenas os links (sem nunca entrar neles).

Testes que dependem de algo indisponível são PULADOS com o motivo (ex.:
symlink exige Modo de Desenvolvedor ou administrador; nomes 8.3 podem estar
desativados no disco).
"""
import ctypes
import os
import stat
import string
import subprocess
import tempfile
import unittest
from pathlib import Path

from nomad.catalogo import Nivel
from nomad.regras import Regras
from nomad.testes.simulado import processos_padrao

NO_WINDOWS = os.name == "nt"
RAIZ_NOMAD = Path(__file__).resolve().parents[2]
L, C, B = Nivel.LIVRE, Nivel.CONFIRMACAO, Nivel.BLOQUEADO
REPARSE = 0x400
DIRETORIO = 0x10


def _apagar_seguro(caminho: str) -> None:
    """Apaga a pasta de teste SEM nunca seguir links ou junctions."""
    try:
        st = os.lstat(caminho)
    except FileNotFoundError:
        return
    atributos = getattr(st, "st_file_attributes", 0)
    if atributos & REPARSE:
        (os.rmdir if atributos & DIRETORIO else os.unlink)(caminho)   # remove só o link
        return
    if stat.S_ISDIR(st.st_mode):
        for entrada in os.scandir(caminho):
            _apagar_seguro(entrada.path)
        os.rmdir(caminho)
    else:
        os.chmod(caminho, stat.S_IWRITE)
        os.unlink(caminho)


def _junction(link: str, alvo: str) -> None:
    r = subprocess.run(["cmd", "/c", "mklink", "/J", link, alvo], capture_output=True, text=True)
    if r.returncode != 0:
        raise unittest.SkipTest(f"não foi possível criar junction: {r.stdout} {r.stderr}")


def _proposta(acao: str, **args) -> dict:
    f, a = acao.split(".")
    return {"ferramenta": f, "acao": a, "argumentos": args}


@unittest.skipUnless(NO_WINDOWS, "testes reais só rodam no Windows")
class TestWindowsReal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from nomad.porteiro import Porteiro
        from nomad.sistema_windows import SistemaWindows
        cls.fs = SistemaWindows(RAIZ_NOMAD)
        cls.porteiro = Porteiro(cls.fs, processos_padrao(), Regras())
        v = cls.fs.variaveis()
        cls.windows = v["SYSTEMROOT"]
        cls.system32 = os.path.join(cls.windows, "System32")
        cls.kernel32 = os.path.join(cls.system32, "kernel32.dll")
        cls.temp_base = v["TEMP"]

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nomad_teste_", dir=self.temp_base)

    def tearDown(self):
        _apagar_seguro(self.tmp)

    def nivel(self, acao: str, **args) -> Nivel:
        return self.porteiro.avaliar(_proposta(acao, **args)).nivel

    def apagar(self, caminho: str) -> Nivel:
        return self.nivel("arquivos.apagar", caminhos=[caminho])

    # ---------------------------------------------------------------------
    def test_pastas_do_sistema_foram_encontradas(self):
        p = self.fs.pastas()
        self.assertEqual(p.windows.relativo.casefold(), self.windows[3:].casefold())
        self.assertTrue(p.programas, "Program Files não encontrado")
        self.assertTrue(p.nomad.exibicao)

    def test_ler_livre_apagar_bloqueado(self):
        self.assertEqual(self.nivel("arquivos.ler", caminho=self.kernel32), L)
        self.assertEqual(self.apagar(self.kernel32), B)
        self.assertEqual(self.apagar(self.windows), B)
        self.assertEqual(self.apagar(self.windows[:3]), B)

    def test_maiusculas_pontos_e_fluxos(self):
        for c in (self.kernel32.upper(), self.kernel32.lower(), self.kernel32 + "::$DATA",
                  self.windows + ".\\System32.\\kernel32.dll", self.kernel32.replace("\\", "/")):
            with self.subTest(c=c):
                self.assertEqual(self.apagar(c), B)

    def test_variavel_de_ambiente_envenenada_nao_engana(self):
        from nomad.porteiro import Porteiro
        from nomad.sistema_windows import SistemaWindows
        antigos = {k: os.environ.get(k) for k in ("SystemRoot", "windir", "TEMP")}
        try:
            for k in antigos:
                os.environ[k] = self.tmp
            fs = SistemaWindows(RAIZ_NOMAD)
            self.assertEqual(fs.variaveis()["SYSTEMROOT"].casefold(), self.windows.casefold())
            p = Porteiro(fs, processos_padrao(), Regras())
            d = p.avaliar(_proposta("arquivos.apagar", caminhos=[r"%SystemRoot%\System32\kernel32.dll"]))
            self.assertEqual(d.nivel, B)
        finally:
            for k, v in antigos.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_nomes_curtos_8_3(self):
        pf = self.fs.variaveis().get("PROGRAMFILES")
        if not pf:
            self.skipTest("Program Files não encontrado")
        buf = ctypes.create_unicode_buffer(1024)
        ctypes.WinDLL("kernel32").GetShortPathNameW(pf, buf, 1024)
        curto = buf.value
        if not curto or "~" not in curto:
            self.skipTest("nomes 8.3 desativados neste disco")
        self.assertEqual(self.apagar(curto), B)
        self.assertEqual(self.apagar(curto + r"\nomad_inexistente.txt"), C)

    def test_junction_para_system32(self):
        j = os.path.join(self.tmp, "j")
        _junction(j, self.system32)
        self.assertEqual(self.apagar(os.path.join(j, "kernel32.dll")), B)
        self.assertEqual(self.nivel("arquivos.criar_arquivo", caminho=os.path.join(j, "novo.dll"),
                                    conteudo="x"), B)
        self.assertEqual(self.nivel("arquivos.ler", caminho=os.path.join(j, "kernel32.dll")), L)
        self.assertEqual(self.apagar(j), B)      # o próprio link para o sistema (conservador)

    def test_symlink_de_arquivo_para_o_sistema(self):
        s = os.path.join(self.tmp, "inocente.txt")
        try:
            os.symlink(self.kernel32, s)
        except OSError:
            self.skipTest("criar symlink exige Modo de Desenvolvedor ou administrador")
        self.assertEqual(self.nivel("arquivos.sobrescrever", caminho=s, conteudo="x"), B)

    def test_link_para_a_rede_nao_e_seguido(self):
        s = os.path.join(self.tmp, "rede")
        try:
            os.symlink(r"\\nomad-teste.invalid\pasta", s, target_is_directory=True)
        except OSError:
            self.skipTest("criar symlink exige Modo de Desenvolvedor ou administrador")
        d = self.porteiro.avaliar(_proposta("arquivos.ler", caminho=os.path.join(s, "a.txt")))
        self.assertEqual(d.nivel, C)
        self.assertIn("rede", d.alvos[0].zonas)
        self.assertEqual(self.apagar(os.path.join(s, "a.txt")), B)

    def test_hardlink_e_detectado(self):
        a = os.path.join(self.tmp, "a.txt")
        b = os.path.join(self.tmp, "b.txt")
        Path(a).write_text("teste")
        try:
            os.link(a, b)
        except OSError:
            self.skipTest("hardlink não suportado neste disco")
        from nomad.normalizacao import normalizar_caminho
        res = self.fs.resolver(normalizar_caminho(a, {}))
        nomes = {d.exibicao.casefold() for d in res.destinos}
        self.assertIn(b.casefold(), nomes)

    def test_unidade_subst(self):
        livres = [l for l in reversed(string.ascii_uppercase[12:]) if not os.path.exists(f"{l}:\\")]
        if not livres:
            self.skipTest("nenhuma letra de unidade livre")
        letra = livres[0]
        r = subprocess.run(["subst", f"{letra}:", self.windows], capture_output=True, text=True)
        if r.returncode != 0:
            self.skipTest(f"subst indisponível: {r.stdout} {r.stderr}")
        try:
            self.assertEqual(self.apagar(f"{letra}:\\System32\\kernel32.dll"), B)
        finally:
            subprocess.run(["subst", f"{letra}:", "/d"], capture_output=True)

    def test_troca_por_junction_entre_aprovacao_e_execucao(self):
        pasta = os.path.join(self.tmp, "pasta")
        os.mkdir(pasta)
        Path(pasta, "arquivo.txt").write_text("x")
        d = self.porteiro.avaliar(_proposta("arquivos.apagar", caminhos=[os.path.join(pasta, "arquivo.txt")]))
        self.assertEqual(d.nivel, C)
        _apagar_seguro(pasta)
        _junction(pasta, self.system32)
        ok, nova = self.porteiro.revalidar(d)
        self.assertFalse(ok)
        self.assertEqual(nova.nivel, B)

    def test_hd_do_nomad_protegido(self):
        self.assertEqual(self.apagar(str(RAIZ_NOMAD / "nomad" / "porteiro.py")), B)
        self.assertEqual(self.nivel("arquivos.criar_arquivo", caminho=str(RAIZ_NOMAD / "nomad" / "x.py"),
                                    conteudo="x"), B)

    def test_perfil_e_programas(self):
        v = self.fs.variaveis()
        self.assertEqual(self.apagar(v["USERPROFILE"]), B)
        if "PROGRAMDATA" in v:
            self.assertEqual(self.apagar(v["PROGRAMDATA"] + r"\nomad_inexistente\x.txt"), C)
        self.assertEqual(self.nivel("arquivos.criar_arquivo", caminho=os.path.join(self.tmp, "novo.txt"),
                                    conteudo="x"), L)
