"""Etapa C: lista oficial de downloads, baixador (retomada, hash, hosts) e primeira abertura."""
import hashlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomad import baixador as bx
from nomad import ed25519, idioma, integridade, primeira_abertura, versoes

RAIZ_REAL = Path(__file__).resolve().parents[2]


def item(conteudo: bytes, chave="motor_cuda", destino="motor/koboldcpp.exe") -> bx.Item:
    return bx.Item(chave, "https://github.com/x/y/releases/download/v1/a.exe", len(conteudo),
                   hashlib.sha256(conteudo).hexdigest(), destino)


class Resposta(io.BytesIO):
    def __init__(self, dados: bytes, status: int = 200, cair_depois: int | None = None):
        super().__init__(dados)
        self.status = status
        self.cair_depois = cair_depois

    def read(self, n=-1):
        if self.cair_depois is not None and self.tell() >= self.cair_depois:
            raise ConnectionResetError("a internet caiu")
        if self.cair_depois is not None:
            n = min(n, self.cair_depois - self.tell())
        return super().read(n)


class Servidor:
    """Faz o papel do GitHub/Hugging Face: guarda os pedidos e entende o Range."""

    def __init__(self, dados: bytes, respeita_range=True, quedas=0):
        self.dados, self.respeita_range, self.quedas = dados, respeita_range, quedas
        self.pedidos: list[int] = []

    def __call__(self, url, inicio):
        self.pedidos.append(inicio)
        if inicio and self.respeita_range:
            corpo, status = self.dados[inicio:], 206
        else:
            corpo, status = self.dados, 200
        cair = None
        if self.quedas:
            self.quedas -= 1
            cair = len(corpo) // 2
        return Resposta(corpo, status, cair)


class Base(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.raiz, True)
        idioma.definir("pt")


class TestLista(unittest.TestCase):
    def test_lista_oficial_e_valida_e_bate_com_o_modelos_json(self):
        lista = bx.carregar_lista(RAIZ_REAL)
        self.assertEqual(set(lista), {"motor_cuda", "motor_sem_cuda", "motor_pc_antigo", "modelo_normal",
                                      "modelo_lite"})
        config = versoes.carregar_config(RAIZ_REAL)
        for tipo, chave in primeira_abertura.MOTOR_POR_TIPO.items():
            self.assertEqual(lista[chave].destino, config.motores[tipo])
        self.assertEqual(lista["modelo_normal"].destino, config.geral["normal"][1].arquivo
                         if config.geral["normal"][0].ram_minima_gb else config.geral["normal"][0].arquivo)
        self.assertIn(lista["modelo_lite"].destino, [c.arquivo for c in config.geral["lite"]])
        self.assertTrue(lista["modelo_normal"].destino.endswith("Q4_K_M.gguf"))     # sem quantização menor
        for i in lista.values():
            self.assertTrue(bx.host_permitido(i.url), i.url)

    def test_hosts(self):
        for ok in ("https://github.com/a", "https://huggingface.co/a", "https://cdn-lfs.hf.co/a",
                   "https://cas-bridge.xethub.hf.co/a", "https://release-assets.githubusercontent.com/a"):
            self.assertTrue(bx.host_permitido(ok), ok)
        for ruim in ("http://github.com/a", "https://huggingface.co.malvado.com/a", "https://malvado.com/hf.co",
                     "https://evilhf.co/a", "ftp://github.com/a", "https://gist.github.com.x.io/a"):
            self.assertFalse(bx.host_permitido(ruim), ruim)

    def test_item_estranho_invalida_a_lista(self):
        raiz = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, raiz, True)
        (raiz / "nomad").mkdir()
        bom = {"url": "https://github.com/a", "tamanho": 1, "sha256": "a" * 64, "destino": "motor/x.exe"}
        for ruim in ({"url": "https://malvado.com/a"}, {"destino": "nomad/inicio.py"}, {"destino": "../x"},
                     {"sha256": "xyz"}, {"tamanho": 0}, {"destino": "pcs/x"}):
            (raiz / "nomad" / "downloads.json").write_text(json.dumps({"itens": {"x": {**bom, **ruim}}}))
            with self.subTest(ruim=ruim), self.assertRaises(bx.ErroDownload):
                bx.carregar_lista(raiz)

    def test_redirecionamento_para_fora_e_bloqueado(self):
        h = bx._SoPermitidos()
        with self.assertRaises(bx.ErroDownload):
            h.redirect_request(None, None, 302, "", {}, "https://malvado.com/modelo.gguf")


class TestBaixar(Base):
    def test_baixa_confere_e_coloca_no_lugar(self):
        dados = b"motor" * 1000
        it = item(dados)
        visto = []
        e = bx.baixar(self.raiz, it, lambda f, t: visto.append((f, t)), abrir=Servidor(dados))
        self.assertEqual((self.raiz / "motor" / "koboldcpp.exe").read_bytes(), dados)
        self.assertEqual((e.caminho, e.tamanho, e.sha256), ("motor/koboldcpp.exe", len(dados), it.sha256))
        self.assertFalse(bx.caminho_parcial(self.raiz, it).exists())
        self.assertEqual(visto[-1], (len(dados), len(dados)))

    def test_continua_de_onde_parou(self):
        dados = bytes(range(256)) * 400
        it = item(dados)
        parcial = bx.caminho_parcial(self.raiz, it)
        parcial.parent.mkdir(parents=True)
        parcial.write_bytes(dados[:30000])
        srv = Servidor(dados)
        bx.baixar(self.raiz, it, abrir=srv)
        self.assertEqual(srv.pedidos, [30000])
        self.assertEqual((self.raiz / it.destino).read_bytes(), dados)

    def test_servidor_sem_range_recomeca(self):
        dados = b"x" * 5000 + b"y" * 5000
        it = item(dados)
        parcial = bx.caminho_parcial(self.raiz, it)
        parcial.parent.mkdir(parents=True)
        parcial.write_bytes(b"lixo")
        bx.baixar(self.raiz, it, abrir=Servidor(dados, respeita_range=False))
        self.assertEqual((self.raiz / it.destino).read_bytes(), dados)

    def test_internet_cai_e_volta(self):
        dados = b"abc" * 20000
        it = item(dados)
        srv = Servidor(dados, quedas=2)
        bx.baixar(self.raiz, it, abrir=srv, esperar=lambda _s: None)
        self.assertEqual(len(srv.pedidos), 3)
        self.assertGreater(srv.pedidos[1], 0)                        # continuou, não recomeçou
        self.assertEqual((self.raiz / it.destino).read_bytes(), dados)

    def test_internet_nao_volta(self):
        dados = b"abc" * 20000
        it = item(dados)
        with self.assertRaises(bx.ErroDownload):
            bx.baixar(self.raiz, it, abrir=Servidor(dados, quedas=99), esperar=lambda _s: None)
        self.assertTrue(bx.caminho_parcial(self.raiz, it).exists())   # o que veio fica guardado

    def test_hash_errado_apaga_e_nao_instala(self):
        dados = b"modelo" * 1000
        it = item(dados)
        trocado = b"MODELO" * 1000
        with self.assertRaises(bx.ErroDownload) as ctx:
            bx.baixar(self.raiz, it, abrir=Servidor(trocado))
        self.assertIn("SHA-256", str(ctx.exception))
        self.assertFalse((self.raiz / it.destino).exists())
        self.assertFalse(bx.caminho_parcial(self.raiz, it).exists())

    def test_maior_que_o_esperado(self):
        dados = b"a" * 1000
        it = item(dados)
        with self.assertRaises(bx.ErroDownload):
            bx.baixar(self.raiz, it, abrir=Servidor(dados + b"extra"))
        self.assertFalse((self.raiz / it.destino).exists())

    def test_sem_espaco(self):
        it = item(b"a" * 1000)
        with mock.patch.object(bx.shutil, "disk_usage", return_value=SimpleNamespace(free=10)), \
                self.assertRaises(bx.ErroDownload):
            bx.baixar(self.raiz, it, abrir=Servidor(b"a" * 1000))

    def test_cancelar_guarda_o_parcial(self):
        dados = b"z" * 50000
        it = item(dados)

        def progresso(feito, _total):
            if feito > 20000:
                raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            bx.baixar(self.raiz, it, progresso, abrir=Servidor(dados))
        self.assertGreater(bx.ja_baixado(self.raiz, it), 0)
        self.assertFalse((self.raiz / it.destino).exists())

    def test_erro_http_definitivo(self):
        import urllib.error

        def abrir(url, inicio):
            raise urllib.error.HTTPError(url, 404, "não existe", {}, None)
        with self.assertRaises(bx.ErroDownload):
            bx.baixar(self.raiz, item(b"a"), abrir=abrir, esperar=lambda _s: None)


class TestRegistrar(Base):
    def test_continua_oficial_depois_do_download(self):
        (self.raiz / "nomad").mkdir()
        (self.raiz / "nomad" / "x.py").write_text("print(1)\n")
        semente = bytes(range(32))
        publica = ed25519.chave_publica(semente)
        m = integridade.gerar_manifesto(self.raiz)
        m = integridade.Manifesto(m.arquivos, m.gerado_em, m.versao_nomad, m.tamanho_bloco,
                                  integridade.assinar_codigo(semente, m.arquivos.values()))
        integridade.salvar_manifesto(self.raiz, m)
        self.assertEqual(integridade.estado_assinatura(m, publica), "oficial")
        dados = b"motor" * 100
        e = bx.baixar(self.raiz, item(dados), abrir=Servidor(dados))
        novo = bx.registrar(self.raiz, m, [e])
        self.assertEqual(integridade.estado_assinatura(novo, publica), "oficial")
        relido = integridade.carregar_manifesto(self.raiz)
        self.assertIn("motor/koboldcpp.exe", relido.arquivos)
        self.assertTrue(integridade.verificar(self.raiz, relido).ok)


class TestPrimeiraAbertura(Base):
    def sessao(self, motor_tipo="cuda", versao_rec="normal"):
        (self.raiz / "nomad").mkdir()
        shutil.copy(RAIZ_REAL / "nomad" / "modelos.json", self.raiz / "nomad")
        shutil.copy(RAIZ_REAL / "nomad" / "downloads.json", self.raiz / "nomad")
        (self.raiz / "nomad" / "x.py").write_text("x = 1\n")
        m = integridade.gerar_manifesto(self.raiz)
        integridade.salvar_manifesto(self.raiz, m)
        rec = SimpleNamespace(versao=versao_rec, motor_tipo=motor_tipo)
        return SimpleNamespace(raiz=self.raiz, escolha=SimpleNamespace(recomendacao=rec),
                               config=versoes.carregar_config(self.raiz),
                               compat=SimpleNamespace(hardware=SimpleNamespace(ram_total_gb=32.0)),
                               manifesto=m, faltando_extras=(), avisos_extra=[])

    def falso_baixar(self, chamados):
        def baixar(raiz, it, progresso=None):
            chamados.append(it.chave)
            destino = Path(raiz) / it.destino
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(it.chave.encode())
            return integridade.Entrada(it.destino, len(it.chave), hashlib.sha256(it.chave.encode()).hexdigest())
        return baixar

    def test_nomad_p_baixa_motor_e_modelo_normal(self):
        s = self.sessao()
        chamados, linhas = [], []
        ok = primeira_abertura.oferecer(s, "p", lambda _r: "s", linhas.append, self.falso_baixar(chamados))
        self.assertTrue(ok)
        self.assertEqual(chamados, ["motor_cuda", "modelo_normal"])
        texto = "\n".join(linhas)
        self.assertIn("5,7 GB", texto)            # tamanho do modelo Normal, em GB como o Windows mostra
        self.assertIn("espaço livre", texto)
        self.assertIn("modelo/normal/qwen_qwen3.5-9b-q4_k_m.gguf", s.manifesto.arquivos)
        self.assertTrue(integridade.verificar(self.raiz, integridade.carregar_manifesto(self.raiz)).ok)
        self.assertEqual(primeira_abertura.itens_necessarios(s, "p"), [])    # nada mais a baixar

    def test_nomad_l_baixa_o_lite_e_pc_sem_nvidia_baixa_motor_sem_cuda(self):
        s = self.sessao(motor_tipo="sem_cuda")
        self.assertEqual([i.chave for i in primeira_abertura.itens_necessarios(s, "l")],
                         ["motor_sem_cuda", "modelo_lite"])

    def test_recusar_nao_baixa_nada(self):
        s = self.sessao()
        chamados, linhas = [], []
        self.assertFalse(primeira_abertura.oferecer(s, "p", lambda _r: "n", linhas.append,
                                                    self.falso_baixar(chamados)))
        self.assertEqual(chamados, [])
        self.assertIn("/baixar", "\n".join(linhas))
        self.assertIn("/baixar", s.avisos_extra[0])          # o aviso volta depois do banner do chat

    def test_pergunta_e_amarela_de_rede_com_s_n(self):
        s = self.sessao()
        perguntas = []
        primeira_abertura.oferecer(s, "p", lambda r: perguntas.append(r) or "n", lambda _l: None,
                                   self.falso_baixar([]))
        self.assertIn("[S/N]", perguntas[0])
        self.assertIn("internet", perguntas[0])

    def test_nomad_0_e_modelo_que_ja_existe_nao_baixam(self):
        s = self.sessao()
        self.assertEqual(primeira_abertura.itens_necessarios(s, "0"), [])
        outro = self.raiz / "modelo" / "normal" / "Qwen_Qwen3.5-9B-IQ4_XS.gguf"   # outro modelo Normal da lista
        outro.parent.mkdir(parents=True)
        outro.write_bytes(b"x")
        self.assertEqual([i.chave for i in primeira_abertura.itens_necessarios(s, "p")], ["motor_cuda"])

    def test_cancelar_no_meio(self):
        s = self.sessao()
        linhas = []

        def baixar(raiz, it, progresso=None):
            raise KeyboardInterrupt
        self.assertFalse(primeira_abertura.oferecer(s, "p", lambda _r: "s", linhas.append, baixar))
        self.assertIn("pausado", "\n".join(linhas))
        self.assertIn("/baixar", s.avisos_extra[0])

    def test_falta_espaco_nao_pergunta(self):
        s = self.sessao()
        perguntas = []
        with mock.patch.object(bx.shutil, "disk_usage", return_value=SimpleNamespace(free=1024)):
            linhas = []
            primeira_abertura.oferecer(s, "p", lambda r: perguntas.append(r) or "s", linhas.append,
                                       self.falso_baixar([]))
        self.assertEqual(perguntas, [])
        self.assertIn("Não há espaço", "\n".join(linhas))


if __name__ == "__main__":
    unittest.main()


class TestMotorCopiadoDeOutraCopia(Base):
    """Motor e modelo copiados (sem estar no manifesto) entram se baterem com a lista oficial (inicio.py)."""

    def preparar(self, conteudo_lista: bytes, conteudo_disco: bytes):
        from nomad import inicio
        (self.raiz / "nomad").mkdir()
        (self.raiz / "nomad" / "x.py").write_text("x = 1\n")
        m = integridade.gerar_manifesto(self.raiz)
        integridade.salvar_manifesto(self.raiz, m)
        it = item(conteudo_lista)
        (self.raiz / "motor").mkdir()
        (self.raiz / it.destino).write_bytes(conteudo_disco)
        resultado = integridade.verificar(self.raiz, m)
        travas = [mock.patch.object(inicio, "RAIZ", self.raiz),
                  mock.patch.object(bx, "carregar_lista", lambda _r: {"motor_cuda": it})]
        for t in travas:
            t.start()
            self.addCleanup(t.stop)
        return inicio, m, resultado

    def test_aceita_o_que_bate_com_a_lista(self):
        inicio, m, resultado = self.preparar(b"motor oficial", b"motor oficial")
        self.assertFalse(resultado.ok)                                   # "adicionado"
        saida = []
        m2, r2 = inicio._aceitar_da_lista(m, resultado, saida.append, lambda t, _c: t)
        self.assertTrue(r2.ok)
        self.assertIn("motor/koboldcpp.exe", m2.arquivos)
        self.assertTrue(integridade.verificar(self.raiz, integridade.carregar_manifesto(self.raiz)).ok)
        self.assertIn("conferido(s) com a lista oficial", "\n".join(saida))

    def test_recusa_o_que_nao_bate(self):
        inicio, m, resultado = self.preparar(b"motor oficial", b"motor TROCADO")
        m2, r2 = inicio._aceitar_da_lista(m, resultado, lambda _t: None, lambda t, _c: t)
        self.assertFalse(r2.ok)
        self.assertNotIn("motor/koboldcpp.exe", m2.arquivos)

    def test_arquivo_fora_de_motor_e_modelo_nunca_e_aceito(self):
        inicio, m, _ = self.preparar(b"a", b"a")
        (self.raiz / "nomad" / "virus.py").write_text("x\n")
        resultado = integridade.verificar(self.raiz, m)
        _, r2 = inicio._aceitar_da_lista(m, resultado, lambda _t: None, lambda t, _c: t)
        self.assertFalse(r2.ok)
        self.assertIn("nomad/virus.py", [p.caminho for p in r2.problemas])
