"""Partes puras do sistema_windows.py (sem chamar o Windows; rodam em qualquer sistema)."""
import unittest

from nomad.sistema_windows import SistemaWindows, _dividir, _lexico


class TestLogicaWindows(unittest.TestCase):
    def setUp(self):
        # Sem __init__: só os métodos que não chamam o Windows.
        self.s = SistemaWindows.__new__(SistemaWindows)

    def test_dividir(self):
        self.assertEqual(_dividir(r"C:\Windows\System32"), ("C:\\", ["Windows", "System32"]))
        self.assertEqual(_dividir("d:"), ("D:\\", []))
        guid = r"\\?\Volume{0b2c1a4e-1111-2222-3333-444455556666}"
        self.assertEqual(_dividir(guid + r"\Windows"), (guid + "\\", ["Windows"]))
        self.assertIsNone(_dividir(r"\\servidor\pasta"))
        self.assertIsNone(_dividir(r"relativo\x"))

    def test_lexico(self):
        self.assertEqual(_lexico(["a", ".", "b", "..", "c"]), ["a", "c"])
        self.assertIsNone(_lexico(["..", "x"]))

    def test_destinos_de_link(self):
        i = self.s._interpretar_alvo
        self.assertEqual(i(r"\\?\C:\Windows\System32", "D:\\", ["x"]), ("local", ("C:\\", ["Windows", "System32"])))
        self.assertEqual(i(r"\??\C:\Windows", "D:\\", []), ("local", ("C:\\", ["Windows"])))
        self.assertEqual(i(r"\\?\UNC\servidor\pasta", "C:\\", []), ("remoto", r"\\servidor\pasta"))
        self.assertEqual(i(r"\\servidor\pasta", "C:\\", []), ("remoto", r"\\servidor\pasta"))
        self.assertEqual(i(r"..\Windows", "C:\\", ["Users"]), ("local", ("C:\\", ["Windows"])))
        self.assertEqual(i(r"\Windows\System32", "D:\\", ["a"]), ("local", ("D:\\", ["Windows", "System32"])))
        self.assertEqual(i(r"..\..\..\x", "C:\\", ["a"])[0], "estranho")
        self.assertEqual(i(r"\\?\GLOBALROOT\Device\HarddiskVolume2", "C:\\", [])[0], "estranho")
        tipo, (raiz, comps) = i(r"\\?\Volume{0b2c1a4e-1111-2222-3333-444455556666}\Pasta", "C:\\", [])
        self.assertEqual((tipo, comps), ("local", ["Pasta"]))
        self.assertTrue(raiz.startswith("\\\\?\\Volume{"))


if __name__ == "__main__":
    unittest.main()
