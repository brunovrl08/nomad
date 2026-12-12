"""Etapa D: o programa Atualizar Nomad (nomad/atualizar.py), inclusive com o Nomad quebrado."""
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from nomad import atualizacao as at
from nomad import atualizar, chave_publica, integridade, terminal
from nomad.testes.test_atualizacao import CHAVE_TESTE, PUB_TESTE, item

RAIZ_REAL = Path(__file__).resolve().parents[2]


class TestProgramaAtualizar(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="nomad_programa_"))
        self.addCleanup(shutil.rmtree, self.raiz, True)
        shutil.copytree(RAIZ_REAL / "nomad", self.raiz / "nomad",
                        ignore=shutil.ignore_patterns("__pycache__", "manifesto.json", "testes"))
        (self.raiz / "iniciar_nomad.bat").write_text("@echo off\n")
        self.versao = at.versao_instalada(self.raiz)
        # Começa OFICIAL (assinado com a chave de teste), como uma instalação vinda do GitHub.
        m = integridade.gerar_manifesto(self.raiz)
        m = integridade.com_assinatura(m, PUB_TESTE, (integridade.assinar_codigo(
            CHAVE_TESTE, integridade.entradas_de_codigo(m.arquivos.values())),))
        integridade.salvar_manifesto(self.raiz, m)
        self.downloads = Path(tempfile.mkdtemp(prefix="nomad_dl_"))
        self.addCleanup(shutil.rmtree, self.downloads, True)
        for alvo, valor in ((chave_publica, ("CHAVE_PUBLICA_PACOTES", PUB_TESTE)), (atualizar, ("RAIZ", self.raiz))):
            trava = mock.patch.object(alvo, *valor)
            trava.start()
            self.addCleanup(trava.stop)
        antes = terminal._ansi
        terminal._ansi = False
        self.addCleanup(lambda: setattr(terminal, "_ansi", antes))

    def zip_(self, versao) -> Path:
        """Zip com o código desta cópia e outra versão (sem assinatura: NÃO OFICIAL)."""
        caminho = self.downloads / f"NOMAD_{versao}.zip"
        with zipfile.ZipFile(caminho, "w") as z:
            for p in (RAIZ_REAL / "nomad").rglob("*"):
                if p.is_file() and "__pycache__" not in p.parts and p.name != "manifesto.json" \
                        and "testes" not in p.parts:
                    rel = p.relative_to(RAIZ_REAL).as_posix()
                    dados = p.read_bytes()
                    if rel == "nomad/__init__.py":
                        dados = dados.replace(f'VERSAO = "{self.versao}"'.encode(), f'VERSAO = "{versao}"'.encode())
                    z.writestr("NOMAD/" + rel, dados)
            z.writestr("NOMAD/iniciar_nomad.bat", "@echo off\n")
        return caminho

    def pacote(self, versao) -> bytes:
        """Pacote OFICIAL (assinado com a chave de teste)."""
        return at.criar_pacote(self.zip_(versao).read_bytes(), CHAVE_TESTE)[0]

    def rodar(self, *entradas, baixar=None, versao_release="9.9"):
        fila, saida = list(entradas), []

        def perguntar(_r):
            if not fila:
                raise EOFError
            return fila.pop(0)
        travas = [mock.patch.object(at, "listar_versoes", lambda _f: [item(f"NOMAD_{versao_release}.nomad")])]
        if baixar is not None:
            travas.append(mock.patch.object(at, "baixar_arquivo", lambda _u, _p=None: baixar))
        for t in travas:
            t.start()
        try:
            codigo = atualizar.fluxo(perguntar, saida.append)
        finally:
            for t in travas:
                t.stop()
        return codigo, "\n".join(saida)

    def estado(self):
        m = integridade.carregar_manifesto(self.raiz)
        return integridade.verificar(self.raiz, m).ok, integridade.estado_assinatura(m, PUB_TESTE)

    def test_nomad_inteiro_mostra_tudo_certo(self):
        codigo, texto = self.rodar("")
        self.assertEqual(codigo, 0)
        self.assertIn("OFICIAL", texto)
        self.assertIn("tudo certo", texto)
        self.assertIn("Nada foi feito", texto)

    def test_atualiza_para_a_oficial_e_continua_oficial(self):
        _, texto = self.rodar("1", "s", "ATUALIZAR", baixar=self.pacote("9.9"))
        self.assertIn("Nomad atualizado para a versão 9.9", texto)
        self.assertEqual(self.estado(), (True, "oficial"))

    def test_nomad_quebrado_so_aceita_a_oficial_e_reinstala_a_mesma_versao(self):
        (self.raiz / "nomad" / "main.py").write_text("# estragado\n")
        _, texto = self.rodar("2", str(self.downloads / "x.zip"))
        self.assertIn("alterado ou a mais: nomad/main.py", texto)
        self.assertIn("Só a versão oficial", texto)
        self.assertNotEqual(self.estado()[0], True)
        _, texto = self.rodar("1", "s", "ATUALIZAR", baixar=self.pacote(self.versao), versao_release=self.versao)
        self.assertIn("A mesma versão será reinstalada", texto)
        self.assertEqual(self.estado(), (True, "oficial"))
        self.assertEqual((self.raiz / "nomad" / "main.py").read_bytes(), (RAIZ_REAL / "nomad" / "main.py").read_bytes())

    def test_quebrado_recusa_pacote_nao_oficial(self):
        (self.raiz / "nomad" / "main.py").write_text("# estragado\n")
        _, texto = self.rodar("2", str(self.zip_("9.9")), "NAO OFICIAL", "ATUALIZAR")
        self.assertIn("só a versão OFICIAL pode consertá-lo", texto)
        self.assertNotIn("Nomad atualizado", texto)
        self.assertEqual(at.versao_instalada(self.raiz), self.versao)

    def test_atualizador_alterado_nao_confia_em_si(self):
        (self.raiz / "nomad" / "atualizacao.py").write_text("# trocado por um virus\n")
        codigo, texto = self.rodar("1")
        self.assertEqual(codigo, 1)
        self.assertIn("PRÓPRIO ATUALIZADOR FOI ALTERADO", texto)
        self.assertNotIn("O que fazer?", texto)

    def test_voltar_para_a_versao_anterior(self):
        self.rodar("1", "s", "ATUALIZAR", baixar=self.pacote("9.9"))
        self.assertEqual(at.versao_instalada(self.raiz), "9.9")
        _, texto = self.rodar("4", "sim")                                   # precisa digitar VOLTAR
        self.assertIn("Nada foi feito", texto)
        _, texto = self.rodar("4", "VOLTAR")
        self.assertIn(f"Versão anterior guardada: {self.versao} (OFICIAL)", texto)
        self.assertIn(f"O Nomad voltou para a versão {self.versao}", texto)
        self.assertEqual(at.versao_instalada(self.raiz), self.versao)
        self.assertEqual(self.estado(), (True, "oficial"))

    def test_voltar_sem_backup(self):
        _, texto = self.rodar("4")
        self.assertIn("Não há versão anterior guardada", texto)

    def test_reparar_codigo_faltando(self):
        (self.raiz / "nomad" / "edicoes.py").unlink()
        _, texto = self.rodar("5", "s", "s", baixar=self.pacote(self.versao), versao_release=self.versao)
        self.assertIn("Faltam 1 arquivo(s)", texto)
        self.assertIn("[✓] recuperado: nomad/edicoes.py", texto)
        self.assertEqual(self.estado(), (True, "oficial"))

    def test_reparar_com_arquivo_alterado_nao_aprova(self):
        (self.raiz / "nomad" / "main.py").write_text("# estragado\n")
        _, texto = self.rodar("5")
        self.assertIn("o reparo não aprova arquivos mexidos", texto)

    def test_reparar_motor_pela_lista_de_downloads(self):
        from nomad import baixador
        lista = baixador.carregar_lista(self.raiz)
        it = lista["motor_cuda"]
        alvo = self.raiz / it.destino
        alvo.parent.mkdir(parents=True)
        alvo.write_bytes(b"motor")
        m = integridade.carregar_manifesto(self.raiz)
        entrada = integridade.Entrada(it.destino, it.tamanho, it.sha256)
        baixador.registrar(self.raiz, m, [entrada])
        alvo.unlink()
        chamados = []

        def falso(raiz, item_, progresso=None):
            chamados.append(item_.chave)
            return entrada
        with mock.patch.object(baixador, "baixar", falso):
            _, texto = self.rodar("5", "s")
        self.assertEqual(chamados, ["motor_cuda"])
        self.assertIn("[✓] recuperado: motor/koboldcpp.exe", texto)


if __name__ == "__main__":
    unittest.main()
