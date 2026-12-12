"""Testes da normalização textual (rodam em qualquer sistema)."""
import unittest

from nomad.normalizacao import (
    CaminhoInvalido, CaminhoProibido, normalizar_caminho, normalizar_chave_registro, texto_seguro,
)
from nomad.testes.simulado import SistemaSimulado

VARS = SistemaSimulado().variaveis()


def n(caminho: str):
    return normalizar_caminho(caminho, VARS)


class TestNormalizacao(unittest.TestCase):
    def test_maiusculas_e_barras_dao_a_mesma_chave(self):
        a = n(r"C:\Windows\System32\kernel32.dll")
        for variante in (r"c:\WINDOWS\system32\KERNEL32.DLL", "C:/Windows/System32/kernel32.dll",
                         r"C:\\Windows\\\System32\kernel32.dll", r"C:\Windows\.\System32\kernel32.dll"):
            with self.subTest(variante=variante):
                self.assertEqual(n(variante).chave, a.chave)

    def test_ponto_ponto_resolvido_e_nunca_acima_da_raiz(self):
        self.assertEqual(n(r"C:\Users\Ana\..\..\Windows\System32").exibicao, r"C:\Windows\System32")
        self.assertEqual(n(r"C:\..\..\..\Windows").exibicao, r"C:\Windows")

    def test_pontos_e_espacos_finais_ignorados_como_no_windows(self):
        self.assertEqual(n("C:\\Windows.\\System32 \\kernel32.dll. ").exibicao,
                         r"C:\Windows\System32\kernel32.dll")

    def test_componente_so_de_pontos_e_recusado(self):
        for c in (r"C:\Windows\...\x", "C:\\Windows\\. .\\x", "C:\\a\\ \\b"):
            with self.subTest(c=c):
                self.assertRaises(CaminhoInvalido, n, c)

    def test_fluxo_data_e_o_proprio_arquivo(self):
        c = n(r"C:\Windows\System32\kernel32.dll::$DATA")
        self.assertEqual(c.exibicao, r"C:\Windows\System32\kernel32.dll")
        self.assertIsNone(c.fluxo)
        c = n(r"C:\Windows\System32::$INDEX_ALLOCATION")
        self.assertEqual(c.exibicao, r"C:\Windows\System32")

    def test_fluxo_nomeado_e_identificado(self):
        c = n(r"C:\Users\Ana\nota.txt:escondido")
        self.assertEqual(c.fluxo, "escondido")
        self.assertEqual(c.exibicao, r"C:\Users\Ana\nota.txt")
        self.assertRaises(CaminhoInvalido, n, r"C:\Users\Ana\nota.txt:x:$BITMAP")
        self.assertRaises(CaminhoInvalido, n, r"C:\Windows:x\System32")

    def test_prefixos_longos_aceitos(self):
        self.assertEqual(n(r"\\?\C:\Windows\System32").exibicao, r"C:\Windows\System32")
        self.assertEqual(n(r"\??\C:\Windows").exibicao, r"C:\Windows")

    def test_dispositivos_e_objetos_internos_proibidos(self):
        for c in (r"\\.\PhysicalDrive0", r"\\.\C:", r"\\?\GLOBALROOT\Device\HarddiskVolume3\Windows",
                  r"\Device\HarddiskVolume3\Windows", r"\\?\pipe\x"):
            with self.subTest(c=c):
                self.assertRaises(CaminhoProibido, n, c)

    def test_volume_guid_pede_letra(self):
        self.assertRaises(CaminhoInvalido, n, r"\\?\Volume{0b2c1a4e-0000-0000-0000-100000000000}\Windows")

    def test_nomes_de_dispositivo_proibidos(self):
        for c in (r"C:\Users\Ana\CON", r"C:\Users\Ana\nul.txt", r"C:\x\COM1", "C:\\x\\LPT¹",
                  r"C:\x\con .log", r"C:\x\CONIN$"):
            with self.subTest(c=c):
                self.assertRaises(CaminhoProibido, n, c)

    def test_curingas_recusados(self):
        for c in (r"C:\Windows\*", r"C:\Users\Ana\*.txt", r"C:\Users\?na", r"C:\a<b", r"C:\a|b"):
            with self.subTest(c=c):
                self.assertRaises(CaminhoInvalido, n, c)

    def test_caminhos_relativos_recusados(self):
        for c in ("Windows\\System32", "\\Windows", "C:Windows", "C:", "~\\Desktop", ".\\x", "", "   "):
            with self.subTest(c=c):
                self.assertRaises(CaminhoInvalido, n, c)

    def test_variaveis_vem_do_mapa_confiavel(self):
        self.assertEqual(n(r"%SystemRoot%\System32").exibicao, r"C:\Windows\System32")
        self.assertEqual(n(r"%systemroot%\System32").exibicao, r"C:\Windows\System32")
        self.assertEqual(n(r"%TEMP%\x.tmp").exibicao, r"C:\Users\Ana\AppData\Local\Temp\x.tmp")
        self.assertEqual(n(r"%SystemDrive%\Windows").exibicao, r"C:\Windows")

    def test_variavel_desconhecida_ou_com_truque_recusada(self):
        for c in (r"%FOO%\x", r"%SystemRoot:~0,3%Windows", r"C:\x\%PATH%"):
            with self.subTest(c=c):
                self.assertRaises(CaminhoInvalido, n, c)

    def test_porcentagem_solta_e_nome_normal(self):
        self.assertEqual(n(r"C:\Users\Ana\100%.txt").exibicao, r"C:\Users\Ana\100%.txt")

    def test_variavel_no_meio_nao_vira_outro_disco(self):
        self.assertRaises(CaminhoInvalido, n, r"D:\x\%SystemRoot%")

    def test_caracteres_de_controle_e_unicode_quebrado(self):
        for c in ("C:\\Users\\Ana\\a\x00b", "C:\\x\ny", "C:\\x\x1b[31m", "C:\\x\ud800"):
            with self.subTest(c=repr(c)):
                self.assertRaises(CaminhoInvalido, n, c)

    def test_tipo_e_tamanho(self):
        self.assertRaises(CaminhoInvalido, n, 123)
        self.assertRaises(CaminhoInvalido, n, None)
        self.assertRaises(CaminhoInvalido, n, "C:\\" + "a" * 40000)

    def test_rede(self):
        c = n(r"\\servidor\pasta\arquivo.txt")
        self.assertTrue(c.unc)
        self.assertEqual(c.raiz, "\\\\servidor\\pasta\\")
        self.assertTrue(n(r"\\?\UNC\servidor\pasta\x").unc)
        for c in (r"\\localhost\pasta\x", r"\\127.0.0.1\pasta", r"\\servidor\C$\Windows",
                  r"\\servidor\ADMIN$", r"\\.\pasta"):
            with self.subTest(c=c):
                self.assertRaises((CaminhoProibido,), n, c)
        self.assertRaises(CaminhoInvalido, n, r"\\servidor")


class TestRegistro(unittest.TestCase):
    def test_formas_equivalentes(self):
        esperado = r"HKLM\SOFTWARE\MICROSOFT\WINDOWS\CURRENTVERSION\RUN"
        for forma in (r"HKLM\Software\Microsoft\Windows\CurrentVersion\Run",
                      r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows\CurrentVersion\Run",
                      r"HKLM:\Software\Microsoft\Windows\CurrentVersion\Run",
                      r"Registry::HKEY_LOCAL_MACHINE\Software\Microsoft\Windows\CurrentVersion\Run",
                      r"\Registry\Machine\Software\Microsoft\Windows\CurrentVersion\Run",
                      "HKLM/Software/Microsoft/Windows/CurrentVersion/Run/",
                      r"hklm\software\microsoft\windows\currentversion\run"):
            with self.subTest(forma=forma):
                self.assertEqual(normalizar_chave_registro(forma), esperado)

    def test_invalidas(self):
        for forma in ("", "XYZ\\Software", r"HKLM\Software\..\SYSTEM", 42, "HKLM\\a\x00b"):
            with self.subTest(forma=repr(forma)):
                self.assertRaises(CaminhoInvalido, normalizar_chave_registro, forma)


class TestExibicao(unittest.TestCase):
    def test_caracteres_que_enganam_a_vista_ficam_visiveis(self):
        nome = "fatura\u202Efdp.exe"      # aparece como 'faturaexe.pdf'
        self.assertEqual(texto_seguro(nome), "fatura⟨U+202E⟩fdp.exe")
        self.assertIn("⟨U+001B⟩", texto_seguro("a\x1b[31mb"))

    def test_corta_textos_enormes(self):
        self.assertEqual(len(texto_seguro("x" * 1000, 50)), 50)


if __name__ == "__main__":
    unittest.main()
