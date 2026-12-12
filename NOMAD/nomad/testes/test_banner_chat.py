"""Testes da tela de abertura e da interface do chat (rodam em qualquer sistema)."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from nomad import banner, compatibilidade, edicoes, idioma, integridade, preferencias, prompts, versoes
from nomad.identificacao import identificar_pc
from nomad.main import Chat, limpar_entrada
from nomad.sessao import Sessao

RAIZ_REAL = Path(__file__).resolve().parents[2]
GUID = "4c4c4544-0042-3510-8052-b4c04f4e3332"
HW_REFERENCIA = {
    "gerado_em": "2026-11-04T15:00:00-03:00", "windows": {"compativel": True},
    "ram": {"total_gb": 16.0, "livre_gb": 10.0}, "cpu": {"avx": True, "avx2": True},
    "gpus": [{"nome": "NVIDIA GeForce RTX 2060", "fabricante": "NVIDIA", "vram_gb": 6.0, "dedicada": True}],
}



class MotorParado:
    """Motor que nunca liga (estes testes não precisam da IA)."""
    def __init__(self, *_a):
        from nomad.motor import EstadoMotor
        self.estado = EstadoMotor("falhou", "motor desligado nos testes")
        self.cliente = None
    def iniciar(self): pass
    def parar(self): pass
    def esperar(self, _t=None): return self.estado.situacao


class TestBanner(unittest.TestCase):
    def test_referencias_exatas_e_credito_alinhado(self):
        # NOMAD-L é exatamente a referência do documento do projeto; P e D seguem o mesmo desenho.
        self.assertEqual(banner.BANNERS["l"][0], "███╗   ██╗ ██████╗ ███╗   ███╗ █████╗ ██████╗        ██╗")
        self.assertEqual(banner.BANNERS["l"][4], "██║ ╚████║╚██████╔╝██║ ╚═╝ ██║██║  ██║██████╔╝       ███████╗")
        for edicao in ("p", "l", "d", "0"):
            with self.subTest(edicao=edicao):
                linhas, largura = banner.linhas_do_banner(edicao, unicode=True)
                self.assertEqual(largura, 62 if edicao == "0" else 61)
                self.assertTrue(linhas[-1].endswith("Created by: brunovrl08"))
                self.assertEqual(len(linhas[-1]), largura)          # termina na mesma coluna do banner
                self.assertTrue(all(l.startswith(banner.BANNER_NORMAL[i][:44]) for i, l in enumerate(linhas[:6])))

    def test_versao_ascii_mantem_o_credito(self):
        for edicao in ("p", "l", "d", "0"):
            linhas, largura = banner.linhas_do_banner(edicao, unicode=False)
            self.assertTrue(all(ord(c) < 128 for l in linhas for c in l))
            self.assertTrue(linhas[-1].endswith("Created by: brunovrl08"))
            self.assertEqual(len(linhas[-1]), largura)

    def test_prompts_e_cores_diferentes(self):
        self.assertEqual([banner.prompt(c) for c in "pld0"], ["nomad-P> ", "nomad-L> ", "nomad-D> ", "nomad-0> "])
        self.assertEqual(len({edicoes.POR_CODIGO[c].cor for c in "pld0"}), 4)
        self.assertEqual(edicoes.POR_CODIGO["0"].cor, "vermelho")

    def test_tela_inicial_com_a_versao(self):
        linhas, largura = banner.linhas_inicial("5.7", unicode=True)
        self.assertEqual(len(linhas), 7)
        for i, linha in enumerate(linhas[:6]):
            self.assertTrue(linha.startswith(banner.BANNER_NORMAL[i]))         # "NOMAD" de referência
        self.assertIn("███████╗   ███████╗", linhas[0])                         # 5 . 7 desenhados
        self.assertEqual(len(linhas[-1]), largura)
        self.assertTrue(linhas[-1].endswith("Created by: brunovrl08"))
        self.assertEqual(banner.linhas_inicial("5.7-teste", True), banner.linhas_inicial("5.7", True))
        self.assertGreater(banner.linhas_inicial("5.10", True)[1], largura)
        ascii_, _ = banner.linhas_inicial("5.7", unicode=False)
        self.assertTrue(all(ord(c) < 128 for l in ascii_ for c in l))
        self.assertTrue(ascii_[-2].endswith("5.7"))
        saida = []
        banner.mostrar_inicial("5.7", saida.append, limpar=False)
        self.assertIn("Created by: brunovrl08", saida[-2])

    def test_mostrar_so_o_banner(self):
        saida = []
        banner.mostrar("d", False, saida.append, limpar=False)
        self.assertEqual(len(saida), 6 if not banner.suporta_unicode() else 7)
        self.assertIn("Created by: brunovrl08", saida[-1])


class TestMenu(unittest.TestCase):
    def tearDown(self):
        idioma.definir("pt")

    def menu(self, respostas, recomendada="normal", d_disponivel=True):
        fila, saida, pedidos = list(respostas), [], []

        def liberar():
            pedidos.append(1)
            return d_disponivel

        codigo = edicoes.menu(recomendada, "motivo", lambda _p: fila.pop(0) if fila else (_ for _ in ()).throw(EOFError()),
                              saida.append, liberar, lambda: idioma.definir("pt" if idioma.ingles() else "en"))
        return codigo, "\n".join(saida), pedidos

    def test_escolhas(self):
        self.assertEqual(self.menu([""])[0], "p")                       # Enter = recomendada
        self.assertEqual(self.menu([""], recomendada="lite")[0], "l")
        self.assertEqual(self.menu([""], recomendada="emergencia")[0], "0")
        self.assertEqual(self.menu(["0"])[0], "0")
        self.assertEqual(self.menu(["2"])[0], "l")
        codigo, texto, pedidos = self.menu(["3"])
        self.assertEqual((codigo, len(pedidos)), ("d", 1))              # confere se o nomad-D existe aqui
        self.assertIn("nomad-D", texto)

    def test_d_indisponivel_volta_ao_menu(self):
        codigo, texto, pedidos = self.menu(["3", "2"], d_disponivel=False)
        self.assertEqual((codigo, len(pedidos)), ("l", 1))
        self.assertIsNone(self.menu(["3"], d_disponivel=False)[0])       # desistiu (fim da entrada)

    def test_p_em_pc_fraco_pede_confirmacao(self):
        self.assertEqual(self.menu(["1", "n", "2"], recomendada="lite")[0], "l")
        codigo, texto, _ = self.menu(["1", "s"], recomendada="lite")
        self.assertEqual(codigo, "p")
        self.assertIn("abaixo do recomendado", texto)

    def test_idioma_no_menu(self):
        codigo, texto, _ = self.menu(["i", "x", "1"])
        self.assertEqual(codigo, "p")
        self.assertIn("CHOOSE YOUR NOMAD", texto)
        self.assertIn("Invalid option", texto)
        self.assertTrue(idioma.ingles())


class TestEntrada(unittest.TestCase):
    def test_limpeza(self):
        self.assertEqual(limpar_entrada("  oi\x1b[31m mundo\x00 ")[0], "oi[31m mundo")
        self.assertEqual(limpar_entrada("a\tb")[0], "a b")
        texto, cortado = limpar_entrada("x" * 5000)
        self.assertTrue(cortado)
        self.assertEqual(len(texto), 4000)


class TestChat(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="nomad_chat_"))
        (self.raiz / "nomad").mkdir()
        shutil.copy2(RAIZ_REAL / "nomad" / "modelos.json", self.raiz / "nomad" / "modelos.json")
        for rel in ("motor/koboldcpp.exe", "modelo/normal/Qwen_Qwen3.5-9B-Q4_K_M.gguf",
                    "modelo/lite/Qwen_Qwen3.5-4B-Q4_K_M.gguf"):
            p = self.raiz / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")
        manifesto = integridade.gerar_manifesto(self.raiz)
        integridade.salvar_manifesto(self.raiz, manifesto)
        resultado = integridade.verificar(self.raiz, manifesto)
        pc = identificar_pc(self.raiz / "pcs", base_id=GUID)
        compat = compatibilidade.compatibilidade_de_dict(HW_REFERENCIA)
        config = versoes.carregar_config(self.raiz)
        escolha = versoes.escolher(self.raiz, compat.hardware, config)
        self.sessao = Sessao(self.raiz, manifesto, resultado, pc, "indisponível", [], compat, config, escolha,
                             {"leitura_hd_nomad_mb_s": 2500.0}, False)
        self.sessao.definir_edicao("p")

    def tearDown(self):
        idioma.definir("pt")
        shutil.rmtree(self.raiz, ignore_errors=True)

    def conversar(self, *entradas):
        fila = list(entradas)
        prompts, saida = [], []

        def perguntar(p):
            prompts.append(p)
            if not fila:
                raise EOFError
            item = fila.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item

        codigo = Chat(self.sessao, perguntar, saida.append, limpar_tela=False,
                      fabrica_motor=MotorParado).executar()
        return codigo, prompts, "\n".join(saida)

    def test_abertura_e_saida(self):
        codigo, prompts, texto = self.conversar("/sair")
        self.assertEqual(codigo, 0)
        self.assertEqual(prompts, ["nomad-P> "])
        self.assertIn("Created by: brunovrl08", texto)
        self.assertNotIn("INTEGRIDADE", texto)          # nada de painel de status na abertura
        self.assertIn("Até mais", texto)

    def test_status(self):
        _, _, texto = self.conversar("/status", "/sair")
        for trecho in ("INTEGRIDADE", self.sessao.manifesto.impressao_digital, "ESTE PC", "nomad-P", "IA: Normal",
                       "RTX 2060", "2.500 MB/s"):
            self.assertIn(trecho, texto)
        self.assertNotIn("Qwen", texto)            # o nome do modelo só aparece no /modelo

    def test_nome_do_modelo_so_no_modelo(self):
        _, _, texto = self.conversar("/modelo", "/sair")
        self.assertIn("Qwen3.5 9B", texto)

    def test_abertura_mostra_nome_versao_e_oficial(self):
        from nomad import NOME, VERSAO
        _, _, texto = self.conversar("/sair")
        self.assertIn(f"{NOME} {VERSAO} · ", texto)

    def test_ajuda_e_comandos_futuros(self):
        _, _, texto = self.conversar("/ajuda", "/quarentena", "/diagnostico", "/sair")
        self.assertIn("/atualizar", texto)
        self.assertIn("/idioma", texto)
        self.assertIn("A quarentena está vazia", texto)
        self.assertIn("/diagnostico chega na Etapa 7", texto)
        for escondido in ("/assinar_manifesto", "/empacotar", "/proteger", "/destravar", "DESENVOLVEDOR"):
            self.assertNotIn(escondido, texto)                             # só existem no nomad-D
        self.assertIn("/logs", texto)                                      # o /logs é de todo mundo

    def test_comandos_de_manutencao_nao_existem_fora_do_d(self):
        for edicao in ("p", "l"):
            self.sessao.definir_edicao(edicao)
            for cmd in ("/assinar_manifesto", "/empacotar x.zip", "/proteger", "/destravar"):
                with self.subTest(edicao=edicao, cmd=cmd):
                    _, _, texto = self.conversar(cmd, "/sair")
                    self.assertIn("Comando desconhecido", texto)
                    self.assertNotIn("senha", texto.lower())
                    self.assertNotIn("Você quis dizer /assinar", texto)

    def test_nomad_d(self):
        self.sessao.definir_edicao("d")
        _, prompts, texto = self.conversar("/ajuda", "/sair")
        self.assertEqual(prompts[0], "nomad-D> ")
        self.assertIn("DESENVOLVEDOR (nomad-D)", texto)
        self.assertIn("/assinar_manifesto", texto)
        self.assertNotIn("/empacotar", texto)                             # a assinatura só existe no GitHub

    def test_versao_d_sem_senha(self):
        _, prompts, texto = self.conversar("/versao", "3", "/sair")
        self.assertNotIn("SENHA", texto.upper())
        self.assertEqual(prompts[-1], "nomad-D> ")

    def test_idioma(self):
        _, prompts, texto = self.conversar("/idioma en", "/ajuda", "/stauts", "/sair")
        self.assertIn("Language: English", texto)
        self.assertIn("COMMANDS", texto)
        self.assertIn("Did you mean /status?", texto)
        self.assertIn("See you!", texto)
        self.assertEqual(preferencias.ler(self.sessao.pc.pasta, "idioma"), "en")
        self.assertIn("Always reply in clear, professional English", prompts_do_sistema())
        _, _, texto = self.conversar("/language pt", "/sair")
        self.assertIn("Idioma: Português", texto)
        self.assertNotIn("LANGUAGE", prompts_do_sistema())

    def test_comando_desconhecido_sugere(self):
        _, _, texto = self.conversar("/stauts", "/sair")
        self.assertIn("Você quis dizer /status?", texto)

    def test_texto_livre_sem_motor_oferece_descer(self):
        _, _, texto = self.conversar("oi", "n", "/sair")
        self.assertIn("A IA não pôde ser carregada", texto)

    def test_modo_persistente(self):
        _, _, texto = self.conversar("/modo técnico", "/sair")
        self.assertIn("Modo técnico", texto)
        self.assertEqual(preferencias.ler(self.sessao.pc.pasta, "modo"), "tecnico")
        self.conversar("/MODO leigo", "/sair")
        self.assertEqual(preferencias.ler(self.sessao.pc.pasta, "modo"), "leigo")

    def test_versao_abre_o_menu(self):
        _, prompts, texto = self.conversar("/versao", "2", "/status", "/versao", "", "/sair")
        self.assertIn("ESCOLHA O NOMAD", texto)                              # a tela original, sem opções na linha
        self.assertNotIn("/versao p", texto)
        self.assertEqual(prompts[2], "nomad-L> ")
        self.assertIn("Agora: nomad-L · IA Lite", texto)
        self.assertEqual(prompts[-1], "nomad-P> ")                           # Enter = recomendada (P)
        _, _, texto = self.conversar("/versao", "x", "1", "/sair")
        self.assertIn("Opção inválida", texto)
        self.assertIn("Nada foi alterado", texto)

    def test_nomad_0(self):
        _, prompts, texto = self.conversar("/versao", "0", "oi", "/status", "/sair")
        self.assertIn("Modo de Emergência", texto)
        self.assertEqual(prompts[-1], "nomad-0> ")
        self.assertIn("nomad-0 · sem IA", texto)
        self.assertTrue(self.sessao.emergencia)

    def test_ia_falha_e_desce_ate_o_nomad_0(self):
        _, prompts, texto = self.conversar("oi", "s", "oi", "s", "/sair")       # P → L → 0
        self.assertIn("Quer passar para nomad-L? [S/N] ", prompts)
        self.assertIn("Quer passar para o nomad-0 (sem IA)? [S/N] ", prompts)
        self.assertIn("Agora: nomad-0", texto)
        self.assertEqual(prompts[-1], "nomad-0> ")

    def test_ctrl_c_e_fim_de_entrada(self):
        codigo, _, texto = self.conversar(KeyboardInterrupt(), "/ajuda", KeyboardInterrupt(), KeyboardInterrupt())
        self.assertEqual(codigo, 0)
        self.assertIn("Ctrl+C de novo", texto)
        codigo, _, _ = self.conversar()        # EOF logo de cara
        self.assertEqual(codigo, 0)

    def test_modelo(self):
        _, _, texto = self.conversar("/modelo", "/sair")
        self.assertIn("✓ em uso", texto)
        self.assertIn("não está no HD", texto)

    def test_status_completo(self):
        _, _, texto = self.conversar("/status completo", "/sair")
        self.assertIn("modo completo", texto)
        (self.raiz / "motor" / "koboldcpp.exe").write_bytes(b"adulterado")
        _, _, texto = self.conversar("/status completo", "/sair")
        self.assertIn("problema(s) de integridade", texto)

    def test_assinar_pelo_chat(self):
        self.sessao.definir_edicao("d")
        (self.raiz / "nomad" / "novo.json").write_text(json.dumps({}), encoding="utf-8")
        _, _, texto = self.conversar("/assinar_manifesto", "ASSINAR", "/sair")
        self.assertIn("Impressão digital NOVA", texto)
        self.assertIn("nomad/novo.json", texto)


def prompts_do_sistema() -> str:
    return prompts.montar("normal", "leigo", {}, False)


if __name__ == "__main__":
    unittest.main()
