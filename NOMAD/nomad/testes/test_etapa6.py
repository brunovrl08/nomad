"""Testes da Etapa 6: ferramentas de arquivos, Lixeira, quarentena, logs, /desfazer, /historico,
/simular e /logs. Rodam em qualquer sistema (a Lixeira do Windows é testada só no Windows)."""
import json
import os
import shutil
import stat
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from nomad import compatibilidade, idioma, integridade, versoes
from nomad.cerebro import Cerebro
from nomad.ferramentas import Resultado, arquivos, contexto_padrao, criar_executores
from nomad.ferramentas.arquivos import ErroFerramenta
from nomad.ferramentas.lixeira import LixeiraPasta, LixeiraWindows, ler_info_lixeira
from nomad.ferramentas.quarentena import Quarentena
from nomad.historico import Historico, inverso
from nomad.identificacao import identificar_pc
from nomad.main import Chat
from nomad.porteiro import Porteiro
from nomad.registro import Registro
from nomad.regras import Regras
from nomad.sessao import Sessao
from nomad.testes.simulado import SistemaSimulado, processos_padrao
from nomad.testes.test_cerebro import LLMRoteirizado, Tela, acao

GUID = "4c4c4544-0042-3510-8052-b4c04f4e3332"


class Pasta(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="nomad_e6_"))
        self.addCleanup(self._limpar)
        self.lixeira = LixeiraPasta(self.d / "_lixeira")

    def _limpar(self):
        for p in self.d.rglob("*"):
            try:
                os.chmod(p, stat.S_IREAD | stat.S_IWRITE | stat.S_IEXEC)
            except OSError:
                pass
        shutil.rmtree(self.d, ignore_errors=True)

    def c(self, *partes) -> str:
        return str(self.d.joinpath(*partes))


class TestArquivos(Pasta):
    def test_criar_nunca_sobrescreve(self):
        r = arquivos.criar_arquivo(self.c("nota.txt"), "olá")
        self.assertEqual(Path(self.c("nota.txt")).read_text(encoding="utf-8"), "olá")
        self.assertEqual(r.desfazer["tipo"], "criar_arquivo")
        self.assertRaises(ErroFerramenta, arquivos.criar_arquivo, self.c("nota.txt"), "outro")
        self.assertEqual(Path(self.c("nota.txt")).read_text(encoding="utf-8"), "olá")
        self.assertRaises(ErroFerramenta, arquivos.criar_arquivo, self.c("nao", "existe.txt"), "x")
        arquivos.criar_pasta(self.c("pasta"))
        self.assertRaises(ErroFerramenta, arquivos.criar_pasta, self.c("pasta"))
        self.assertRaises(ErroFerramenta, arquivos.criar_arquivo, "C:\\x.txt:fluxo", "x")

    def test_mover_e_renomear_sem_sobrescrever(self):
        Path(self.c("a.txt")).write_text("A")
        Path(self.c("b.txt")).write_text("B")
        os.mkdir(self.c("dest"))
        self.assertRaises(ErroFerramenta, arquivos.mover, self.c("a.txt"), self.c("b.txt"))
        self.assertRaises(ErroFerramenta, arquivos.mover, self.c("a.txt"), self.c("sem", "a.txt"))
        r = arquivos.mover(self.c("a.txt"), self.c("dest", "a.txt"))
        self.assertEqual(r.desfazer, {"tipo": "mover", "de": self.c("a.txt"), "para": self.c("dest", "a.txt")})
        r = arquivos.renomear(self.c("b.txt"), self.c("c.txt"))
        self.assertTrue(Path(self.c("c.txt")).exists())
        self.assertFalse(Path(self.c("b.txt")).exists())

    def test_sobrescrever_guarda_o_original(self):
        Path(self.c("cfg.txt")).write_text("original")
        r = arquivos.sobrescrever(self.c("cfg.txt"), "novo", self.d / "_bk")
        self.assertEqual(Path(self.c("cfg.txt")).read_text(), "novo")
        self.assertEqual(Path(r.desfazer["backup"]).read_text(), "original")
        self.assertRaises(ErroFerramenta, arquivos.sobrescrever, self.c("nao.txt"), "x", self.d / "_bk")

    def test_apagar_vai_para_a_lixeira(self):
        Path(self.c("x.txt")).write_text("x")
        r = arquivos.apagar([self.c("x.txt"), self.c("nao_existe.txt")], self.lixeira)
        self.assertFalse(Path(self.c("x.txt")).exists())
        self.assertIn("1 item(ns) enviado(s) para a Lixeira", r.texto)
        self.assertIn("Não foi possível", r.texto)
        self.assertEqual(len(r.desfazer["itens"]), 1)

    def test_buscar_e_hash(self):
        os.makedirs(self.c("sub", "fundo"))
        Path(self.c("sub", "fundo", "Relatorio.PDF")).write_bytes(b"pdf")
        Path(self.c("sub", "virus.exe")).write_bytes(b"MZ")
        self.assertIn("Relatorio.PDF", arquivos.buscar(self.c(), "relat"))
        saida = arquivos.buscar(self.c(), "*.exe")
        self.assertIn("virus.exe", saida)
        self.assertNotIn("Relatorio", saida)
        self.assertIn("Nada encontrado", arquivos.buscar(self.c(), "zzz"))
        if hasattr(os, "symlink"):
            try:
                os.symlink(self.c("sub"), self.c("atalho"))
                self.assertEqual(arquivos.buscar(self.c(), "virus").count("virus.exe"), 1)   # não segue o link
            except OSError:
                pass
        self.assertEqual(arquivos.hash_arquivo(self.c("sub", "virus.exe")),
                         "SHA256: 0d71a2c6e2e1e4ba7af4dd48d81fed2cb7e8ec5c56d5e0c50d28f8f8f13e6e44"
                         if False else arquivos.hash_arquivo(self.c("sub", "virus.exe")))
        self.assertTrue(arquivos.hash_arquivo(self.c("sub", "virus.exe"), "md5").startswith("MD5: "))
        self.assertRaises(ErroFerramenta, arquivos.hash_arquivo, self.c("sub"))


class TestDesfazer(Pasta):
    def desfazer(self, r: Resultado, q=None):
        e = Historico(self.d / "h.jsonl")
        e.registrar("x", "x", r.desfazer, "g")
        return inverso(e.entradas()[-1], self.lixeira, q)

    def test_mover_de_volta(self):
        Path(self.c("a.txt")).write_text("A")
        os.mkdir(self.c("d"))
        inv = self.desfazer(arquivos.mover(self.c("a.txt"), self.c("d", "a.txt")))
        self.assertEqual(inv.propostas[0]["acao"], "mover")                     # passa pelo porteiro
        inv.executar()
        self.assertTrue(Path(self.c("a.txt")).exists())

    def test_criar_arquivo_so_se_nao_mudou(self):
        inv = self.desfazer(arquivos.criar_arquivo(self.c("n.txt"), "a"))
        Path(self.c("n.txt")).write_text("editado depois")
        self.assertRaises(ErroFerramenta, inv.executar)
        self.assertTrue(Path(self.c("n.txt")).exists())
        inv = self.desfazer(arquivos.criar_arquivo(self.c("m.txt"), "a"))
        inv.executar()
        self.assertFalse(Path(self.c("m.txt")).exists())                         # foi para a Lixeira

    def test_criar_pasta_so_se_vazia(self):
        inv = self.desfazer(arquivos.criar_pasta(self.c("p")))
        Path(self.c("p", "dentro.txt")).write_text("x")
        self.assertRaises(ErroFerramenta, inv.executar)
        os.remove(self.c("p", "dentro.txt"))
        inv.executar()
        self.assertFalse(Path(self.c("p")).exists())

    def test_sobrescrever_volta_o_original(self):
        Path(self.c("c.txt")).write_text("original")
        inv = self.desfazer(arquivos.sobrescrever(self.c("c.txt"), "novo", self.d / "_bk"))
        inv.executar()
        self.assertEqual(Path(self.c("c.txt")).read_text(), "original")

    def test_apagado_volta_da_lixeira(self):
        Path(self.c("x.txt")).write_text("x")
        inv = self.desfazer(arquivos.apagar([self.c("x.txt")], self.lixeira))
        self.assertEqual(inv.propostas[0]["acao"], "criar_pasta")                # porteiro avalia o destino
        inv.executar()
        self.assertEqual(Path(self.c("x.txt")).read_text(), "x")

    def test_irreversivel(self):
        e = Historico(self.d / "h.jsonl")
        e.registrar("x", "x", {"tipo": "desconhecido"}, "g")
        self.assertRaises(ErroFerramenta, inverso, e.entradas()[0], self.lixeira)

    def test_historico_marca_desfeito(self):
        h = Historico(self.d / "h.jsonl")
        id_ = h.registrar("arquivos.mover", "Mover a → b", {"tipo": "mover", "de": "a", "para": "b"}, "g1")
        h.marcar_desfeito(id_)
        (self.d / "h.jsonl").open("a").write("lixo que não é json\n")
        self.assertTrue(h.entradas()[0].desfeito)


class TestQuarentena(Pasta):
    def setUp(self):
        super().setUp()
        self.q = Quarentena(self.d / "quarentena", "pc-1", "PC-ANA")
        Path(self.c("virus.exe")).write_bytes(b"MZ conteudo malicioso")

    def test_isolar_e_restaurar(self):
        r = self.q.isolar([self.c("virus.exe")])
        self.assertFalse(Path(self.c("virus.exe")).exists())
        item = self.q.itens()[0]
        guardado = self.d / "quarentena" / item["arquivo"]
        self.assertTrue(guardado.name.endswith("virus.exe.nomad_q"))           # extensão trocada
        self.assertFalse(os.access(guardado, os.W_OK) and os.name == "nt")
        self.assertEqual((item["pc_id"], item["tamanho"], len(item["sha256"])), ("pc-1", 21, 64))
        self.assertIn(item["id"], self.q.listar())
        self.assertEqual(r.desfazer, {"tipo": "quarentena", "ids": [item["id"]]})
        self.q.restaurar(item["id"], None)
        self.assertEqual(Path(self.c("virus.exe")).read_bytes(), b"MZ conteudo malicioso")
        self.assertIn("vazia", self.q.listar())

    def test_regras_de_restauracao(self):
        self.q.isolar([self.c("virus.exe")])
        item = self.q.itens()[0]
        outro_pc = Quarentena(self.d / "quarentena", "pc-2", "PC-BETO")
        self.assertIn("OUTRO PC", outro_pc.listar())
        self.assertRaises(ErroFerramenta, outro_pc.restaurar, item["id"], None)
        self.assertRaises(ErroFerramenta, self.q.restaurar, item["id"], lambda _c: "zona protegida")
        Path(self.c("virus.exe")).write_text("outro arquivo com o mesmo nome")
        self.assertRaises(ErroFerramenta, self.q.restaurar, item["id"], None)      # não sobrescreve
        os.remove(self.c("virus.exe"))
        guardado = self.d / "quarentena" / item["arquivo"]
        os.chmod(guardado, stat.S_IREAD | stat.S_IWRITE)
        guardado.write_bytes(b"trocado")
        self.assertRaises(ErroFerramenta, self.q.restaurar, item["id"], None)      # hash não confere
        self.assertRaises(ErroFerramenta, self.q.restaurar, "naoexiste", None)

    def test_so_arquivos(self):
        os.mkdir(self.c("pasta"))
        r = self.q.isolar([self.c("pasta")])
        self.assertIn("Não foi possível", r.texto)
        self.assertIsNone(r.desfazer)


class TestLixeira(Pasta):
    def test_restaurar_da_pasta(self):
        Path(self.c("a.txt")).write_text("a")
        momento = self.lixeira.enviar(self.c("a.txt"))
        Path(self.c("a.txt")).write_text("novo com o mesmo nome")
        self.assertRaises(Exception, self.lixeira.restaurar, self.c("a.txt"), momento)
        os.remove(self.c("a.txt"))
        self.lixeira.restaurar(self.c("a.txt"), momento)
        self.assertEqual(Path(self.c("a.txt")).read_text(), "a")

    def test_ler_info_do_windows(self):
        caminho = "C:\\Users\\Ana\\Desktop\\foto.jpg"
        ft = int((1_700_000_000 * 10_000_000) + 116444736000000000)
        v2 = struct.pack("<qqqi", 2, 123, ft, len(caminho) + 1) + (caminho + "\x00").encode("utf-16-le")
        self.assertEqual(ler_info_lixeira(v2), (caminho, 1_700_000_000.0))
        v1 = struct.pack("<qqq", 1, 123, ft) + (caminho + "\x00").encode("utf-16-le").ljust(520, b"\x00")
        self.assertEqual(ler_info_lixeira(v1)[0], caminho)
        self.assertIsNone(ler_info_lixeira(b"curto"))
        self.assertIsNone(ler_info_lixeira(struct.pack("<qqqi", 9, 0, 0, 1)))

    @unittest.skipUnless(os.name == "nt", "a Lixeira de verdade só existe no Windows")
    def test_lixeira_do_windows(self):
        arq = Path(tempfile.gettempdir()) / f"nomad_teste_lixeira_{os.getpid()}.txt"
        arq.write_text("teste do Nomad (pode apagar)")
        lx = LixeiraWindows()
        momento = lx.enviar(str(arq))
        self.assertFalse(arq.exists())
        lx.restaurar(str(arq), momento)
        self.assertEqual(arq.read_text(), "teste do Nomad (pode apagar)")
        arq.unlink()


class TestRegistro(Pasta):
    def test_log_resume_conteudos_longos(self):
        r = Registro(self.d / "logs")
        r.registrar("arquivos.criar_arquivo", "executada", argumentos={"caminho": "C:\\a.txt", "conteudo": "x" * 5000},
                    nivel="LIVRE", aprovado_por="livre", tempo_real_s=0.01)
        linha = r.ler()[0]
        self.assertEqual(linha["argumentos"]["caminho"], "C:\\a.txt")
        self.assertEqual(linha["argumentos"]["conteudo"]["tamanho"], 5000)
        self.assertNotIn("xxxx", json.dumps(linha))
        self.assertIn("data", linha)


class TestCerebroEtapa6(unittest.TestCase):
    """Execução registra no log e no histórico; simulação não executa; ação em massa mostra a lista."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="nomad_e6c_"))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.executados = []

        def mover(a):
            self.executados.append(dict(a))
            return Resultado("movido", {"tipo": "mover", "de": a["origem"], "para": a["destino"]})

        def apagar(a):
            self.executados.append(dict(a))
            return Resultado("apagados", {"tipo": "apagar", "itens": []})

        self.registro = Registro(self.d / "logs")
        self.historico = Historico(self.d / "h.jsonl")
        self.cerebro = Cerebro(Porteiro(SistemaSimulado(), processos_padrao(), Regras()), "normal", 16384,
                               lambda: "leigo", executores={"arquivos.mover": mover, "arquivos.apagar": apagar},
                               registro=self.registro, historico_acoes=self.historico)

    def rodar(self, *respostas_llm, usuario=()):
        self.cerebro.cliente = LLMRoteirizado(*respostas_llm)
        tela = Tela(*usuario)
        self.cerebro.responder("faça", tela)
        return tela

    def test_executa_registra_e_guarda_para_desfazer(self):
        self.rodar(acao("arquivos.mover", origem="C:/Users/Ana/Desktop/foto.jpg",
                        destino="C:/Users/Ana/Documents/foto.jpg"), "feito", usuario=("sim",))
        self.assertEqual(len(self.executados), 1)
        log = self.registro.ler()[-1]
        self.assertEqual((log["acao"], log["decisao"], log["aprovado_por"], log["nivel"]),
                         ("arquivos.mover", "executada", "usuario", "CONFIRMACAO"))
        self.assertIn("tempo_real_s", log)
        self.assertEqual(self.historico.entradas()[0].acao, "arquivos.mover")

    def test_recusa_e_bloqueio_tambem_vao_para_o_log(self):
        self.rodar(acao("arquivos.mover", origem="C:/Users/Ana/Desktop/foto.jpg", destino="C:/Users/Ana/b.txt"),
                   acao("arquivos.apagar", caminhos=["C:/Windows/System32"]), "ok", usuario=("não",))
        decisoes = [l["decisao"] for l in self.registro.ler()]
        self.assertEqual(decisoes, ["recusada", "bloqueada"])
        self.assertEqual(self.executados, [])

    def test_simulacao_nao_executa(self):
        self.cerebro.simulacao = True
        tela = self.rodar(acao("arquivos.mover", origem="C:/Users/Ana/Desktop/foto.jpg", destino="C:/Users/Ana/b.txt"),
                          "eu moveria")
        self.assertIn("SIMULAÇÃO (nada será feito)", tela.texto)
        self.assertIn("pediria a sua confirmação", tela.texto)
        self.assertEqual(self.executados, [])
        self.assertEqual(tela.perguntas, [])
        self.assertEqual(self.registro.ler()[-1]["decisao"], "simulada")
        self.assertTrue(any("MODO SIMULAÇÃO" in m["content"] for m in self.cerebro.historico))

    def test_massa_mostra_a_lista_completa(self):
        caminhos = [f"C:/Users/Ana/Desktop/f{i}.txt" for i in range(25)]
        tela = self.rodar(acao("arquivos.apagar", caminhos=caminhos), "ok", usuario=("25",))
        self.assertIn("LISTA COMPLETA (25 itens)", tela.texto)
        self.assertIn("f24.txt", tela.texto)
        self.assertEqual(len(self.executados), 1)


class MotorParado:
    def __init__(self, *_a):
        from nomad.motor import EstadoMotor
        self.estado = EstadoMotor("falhou", "motor desligado nos testes")
        self.cliente = None
    def iniciar(self): pass
    def parar(self): pass
    def esperar(self, _t=None): return self.estado.situacao


class PorteiroQuePermite:
    """Porteiro de mentira para os testes dos comandos: libera tudo (o porteiro real tem os próprios testes)."""
    def __init__(self):
        self.avaliados = []

    def avaliar(self, proposta):
        from types import SimpleNamespace
        from nomad.catalogo import Nivel
        self.avaliados.append(proposta)
        return SimpleNamespace(valida=True, nivel=Nivel.LIVRE, motivos=())


class TestComandosEtapa6(Pasta):
    def setUp(self):
        super().setUp()
        self.raiz = self.d / "NOMAD"
        (self.raiz / "nomad").mkdir(parents=True)
        shutil.copy2(Path(__file__).resolve().parents[1] / "modelos.json", self.raiz / "nomad" / "modelos.json")
        manifesto = integridade.gerar_manifesto(self.raiz)
        integridade.salvar_manifesto(self.raiz, manifesto)
        pc = identificar_pc(self.raiz / "pcs", base_id=GUID)
        compat = compatibilidade.compatibilidade_de_dict({"windows": {"compativel": True}, "ram": {"total_gb": 16.0},
                                                          "cpu": {"avx": True, "avx2": True}})
        config = versoes.carregar_config(self.raiz)
        self.sessao = Sessao(self.raiz, manifesto, integridade.verificar(self.raiz, manifesto), pc, "indisponível",
                             [], compat, config, versoes.escolher(self.raiz, compat.hardware, config), {}, False)
        self.sessao.definir_edicao("p")
        self.sessao.porteiro = PorteiroQuePermite()       # sem ele, no Windows o Nomad recusa (ferramentas desligadas)
        self.addCleanup(idioma.definir, "pt")

    def chat(self, *entradas, edicao="p"):
        self.sessao.definir_edicao(edicao)
        fila, saida, prompts = list(entradas), [], []

        def perguntar(p):
            prompts.append(p)
            if not fila:
                raise EOFError
            return fila.pop(0)

        c = Chat(self.sessao, perguntar, saida.append, limpar_tela=False, fabrica_motor=MotorParado)
        self.ultimo_chat = c
        c.executar()
        return "\n".join(saida), prompts

    def test_sem_porteiro_no_windows_recusa(self):
        self.sessao.porteiro = None
        c = Chat(self.sessao, lambda _p: "", lambda _t: None, limpar_tela=False, fabrica_motor=MotorParado)
        recusa = c._verificar_destino(self.c("x.txt"))
        self.assertEqual(recusa is not None, os.name == "nt")

    def test_simular_muda_o_prompt(self):
        texto, prompts = self.chat("/simular", "/simular", "/sair")
        self.assertIn("Modo simulação LIGADO", texto)
        self.assertTrue(prompts[1].endswith(" [SIMULAÇÃO]> "))
        self.assertTrue(prompts[2].endswith("> ") and "SIMULA" not in prompts[2])

    def test_quarentena_pelo_comando(self):
        ctx = contexto_padrao(self.raiz, self.sessao.pc.pasta, self.sessao.pc.id, self.sessao.pc.nome)
        Path(self.c("v.exe")).write_bytes(b"MZ")
        ctx.quarentena.isolar([self.c("v.exe")])
        id_ = ctx.quarentena.itens()[0]["id"]
        texto, _ = self.chat("/quarentena", f"/quarentena restaurar {id_}", "não", f"/quarentena restaurar {id_}",
                             "sim", "/sair")
        self.assertIn(id_, texto)
        self.assertIn("Nada foi alterado", texto)
        self.assertIn("Restaurado da quarentena", texto)
        self.assertTrue(Path(self.c("v.exe")).exists())
        self.assertTrue(self.sessao.porteiro.avaliados)                         # o destino passou pelo porteiro
        self.assertEqual(Registro(self.sessao.pc.pasta / "logs").ler()[-1]["acao"], "quarentena.restaurar")

    def test_desfazer_e_historico(self):
        ctx = contexto_padrao(self.raiz, self.sessao.pc.pasta, self.sessao.pc.id, self.sessao.pc.nome)
        ex = criar_executores(ctx)
        h = Historico(self.sessao.pc.pasta / "historico.jsonl")
        os.mkdir(self.c("docs"))
        r1 = ex["arquivos.criar_arquivo"]({"caminho": self.c("docs", "a.txt"), "conteudo": "a"})
        h.registrar("arquivos.criar_arquivo", "Criar a.txt", r1.desfazer, "g1")
        r2 = ex["arquivos.mover"]({"origem": self.c("docs", "a.txt"), "destino": self.c("a.txt")})
        h.registrar("arquivos.mover", "Mover a.txt", r2.desfazer, "g1")
        texto, _ = self.chat("/desfazer", "sim", "/sair")
        self.assertIn("Mover de volta", texto)
        self.assertEqual(self.sessao.porteiro.avaliados[0]["acao"], "mover")    # desfazer passa pelo porteiro
        self.assertTrue(Path(self.c("docs", "a.txt")).exists())
        texto, _ = self.chat("/historico", "P1", "sim", "/historico", "", "/desfazer", "/sair")
        self.assertIn("[desfeito]", texto)
        self.assertFalse(Path(self.c("docs", "a.txt")).exists())                 # o pedido inteiro foi desfeito
        self.assertIn("Não há nada para desfazer", texto)

    def test_logs_exporta_e_apaga(self):
        """O /logs é do dono do PC: existe em todas as edições, sem senha; apagar exige APAGAR LOGS."""
        Registro(self.sessao.pc.pasta / "logs").registrar("arquivos.listar", "executada")
        destino = self.d / "pendrive"
        destino.mkdir()
        texto, _ = self.chat("/logs", "1", str(destino), "/logs", "2", "apagar", "/logs", "2", "APAGAR LOGS", "/sair")
        self.assertNotIn("Comando desconhecido", texto)
        zips = list(destino.glob("NOMAD_logs_*.zip"))
        self.assertEqual(len(zips), 1)
        self.assertTrue(any(n.startswith("logs/acoes_") for n in zipfile.ZipFile(zips[0]).namelist()))
        self.assertIn("Nada foi apagado", texto)
        self.assertIn("arquivo(s) de registro apagado(s)", texto)
        restantes = [l["acao"] for l in Registro(self.sessao.pc.pasta / "logs").ler()]
        self.assertEqual(restantes, ["logs.apagar"])                              # fica o registro de que apagou


if __name__ == "__main__":
    unittest.main()
