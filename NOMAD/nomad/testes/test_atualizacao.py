"""Testes do sistema de atualização: pacote assinado, GitHub Releases, reparo e /atualizar (rodam em qualquer
sistema, com um GitHub falso: nada vai para a internet)."""
import io
import json
import os
import shutil
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from nomad import atualizacao as at
import hashlib

from nomad import VERSAO, chave_publica, compatibilidade, ed25519, integridade, reparo, versoes
from nomad.identificacao import identificar_pc
from nomad.main import Chat
from nomad.sessao import Sessao

RAIZ_REAL = Path(__file__).resolve().parents[2]
GUID = "4c4c4544-0042-3510-8052-b4c04f4e3332"
class _Resposta:
    """Resposta HTTP falsa (para testar downloads sem internet)."""
    def __init__(self, dados):
        self.b, self.headers = io.BytesIO(dados), {"Content-Length": str(len(dados))}
    def __enter__(self): return self
    def __exit__(self, *_a): return False
    def read(self, n=-1): return self.b.read(n)


REPO = "brunovrl08/nomad"
FONTE = at.Fonte("brunovrl08", "nomad")


def url_de(nome, tag="v9.9", repo=REPO):
    return f"https://github.com/{repo}/releases/download/{tag}/{nome}"


def item(nome, tag="v9.9", tamanho=1, repo=REPO):
    """Um arquivo de Release, como o Nomad leria da API do GitHub."""
    dados = [{"tag_name": tag, "assets": [{"name": nome, "browser_download_url": url_de(nome, tag, repo),
                                           "size": tamanho}]}]
    return at.ler_releases(dados, at.ler_alvo(repo).fonte)[0]


def github_falso(arquivos: dict):
    """Substitui atualizacao._abrir_url: devolve o conteúdo do link pedido."""
    return lambda url: _Resposta(arquivos[url])


CHAVE_TESTE = b"c" * 32                                  # semente (chave privada) de teste
PUB_TESTE = ed25519.chave_publica(CHAVE_TESTE)
PUB_OUTRA = ed25519.chave_publica(b"d" * 32)



class MotorParado:
    """Motor que nunca liga (estes testes não precisam da IA)."""
    def __init__(self, *_a):
        from nomad.motor import EstadoMotor
        self.estado = EstadoMotor("falhou", "motor desligado nos testes")
        self.cliente = None
    def iniciar(self): pass
    def parar(self): pass
    def esperar(self, _t=None): return self.estado.situacao


def zip_nomad(versao="9.9.9-teste", extras=None, raiz_nomad=True, sem=()):
    arquivos = {
        "nomad/__init__.py": f'"""Nomad"""\n\nVERSAO = "{versao}"\n',
        "nomad/inicio.py": "# inicio novo\n",
        "nomad/integridade.py": "# integridade nova\n",
        "nomad/chave_publica.py": "# chave\n",
        "nomad/novo_modulo.py": "# novo\n",
        "nomad/manifesto.json": "{}",
        "README.md": "readme novo\n",
        "iniciar_nomad.bat": "@echo off\r\n",
    }
    for s in sem:
        arquivos.pop(s, None)
    arquivos.update(extras or {})
    buf = io.BytesIO()
    prefixo = "NOMAD/" if raiz_nomad else ""
    with zipfile.ZipFile(buf, "w") as z:
        for d in ("modelo/", "modelo/normal/", "pcs/", "quarentena/"):
            z.writestr(prefixo + d, "")
        for rel, conteudo in arquivos.items():
            z.writestr(prefixo + rel, conteudo)
    return buf.getvalue()


class TestPacote(unittest.TestCase):
    def test_ida_e_volta(self):
        pacote, conteudo = at.criar_pacote(zip_nomad(), CHAVE_TESTE)
        cab, aberto = at.abrir_pacote(pacote, PUB_TESTE)
        self.assertEqual(cab["versao"], "9.9.9-teste")
        self.assertEqual(aberto.arquivos, conteudo.arquivos)
        self.assertNotIn("nomad/manifesto.json", aberto.arquivos)
        self.assertIn("README.md", aberto.arquivos)

    def test_zip_sem_pasta_raiz(self):
        self.assertIn("nomad/inicio.py", at.ler_zip(zip_nomad(raiz_nomad=False)).arquivos)

    def test_chave_errada_ou_alteracao_sao_recusadas(self):
        pacote, _ = at.criar_pacote(zip_nomad(), CHAVE_TESTE)
        self.assertRaises(at.ErroAssinatura, at.abrir_pacote, pacote, PUB_OUTRA)
        for posicao in (len(at.MAGICO) + 5, len(pacote) - 10, len(pacote) // 2):
            with self.subTest(posicao=posicao):
                adulterado = bytearray(pacote)
                adulterado[posicao] ^= 0x01
                self.assertRaises(at.ErroAtualizacao, at.abrir_pacote, bytes(adulterado), PUB_TESTE)

    def test_nao_e_pacote(self):
        with self.assertRaises(at.ErroAtualizacao) as ctx:
            at.abrir_pacote(b"<!DOCTYPE html><html>Google Drive</html>", PUB_TESTE)
        self.assertIn("página da web", str(ctx.exception))
        self.assertRaises(at.ErroAtualizacao, at.abrir_pacote, b"PK\x03\x04qualquer", PUB_TESTE)
        self.assertRaises(at.ErroAtualizacao, at.abrir_pacote, at.MAGICO + b"x", PUB_TESTE)

    def test_zips_maliciosos(self):
        casos = {
            "subindo pasta": {"nomad/../../Windows/x.dll": "x"},
            "python": {"python/python.exe": "MZ"},
            "motor": {"motor/koboldcpp.exe": "MZ"},
            "modelo": {"modelo/normal/falso.gguf": "x"},
            "dados": {"pcs/x/log.jsonl": "x"},
            "config": {"config/atualizacao.json": "{}"},
            "pyc": {"nomad/__pycache__/porteiro.cpython-312.pyc": "x"},
            "raiz estranha": {"autorun.inf": "x"},
            "dois pontos": {"nomad/a.py:fluxo": "x"},
        }
        for nome, extra in casos.items():
            with self.subTest(caso=nome):
                self.assertRaises(at.ErroAtualizacao, at.ler_zip, zip_nomad(extras=extra))

    def test_link_e_repetido_e_faltando(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            info = zipfile.ZipInfo("NOMAD/nomad/link.py")
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, "/etc/passwd")
        self.assertRaises(at.ErroAtualizacao, at.ler_zip, buf.getvalue())
        self.assertRaises(at.ErroAtualizacao, at.ler_zip, zip_nomad(extras={"nomad/INICIO.py": "x"}))
        self.assertRaises(at.ErroAtualizacao, at.ler_zip, zip_nomad(sem=("nomad/chave_publica.py",)))
        self.assertRaises(at.ErroAtualizacao, at.ler_zip, b"isto nao e zip")
        with mock.patch.object(at, "LIMITE_ARQUIVOS", 3):
            self.assertRaises(at.ErroAtualizacao, at.ler_zip, zip_nomad())

    def test_versao(self):
        self.assertEqual(at.versao_tupla("0.4.5-etapa4.5"), (0, 4, 5))
        self.assertEqual(at.versao_tupla("1.10.0"), (1, 10, 0))
        self.assertIsNone(at.versao_tupla("etapa5"))
        self.assertRaises(at.ErroAtualizacao, at.ler_zip, zip_nomad(versao="sem-numero"))

    def test_formato_novo_de_versao(self):
        v = at.versao_tupla
        self.assertEqual(v("5.6"), (5, 6, 0))
        self.assertTrue(v("5.6") > v("0.5.5-etapa5"))          # o formato novo é sempre mais novo que o antigo
        self.assertTrue(v("5.10") > v("5.9"))
        self.assertTrue(v("6.0") > v("5.10"))
        for ruim in ("5", "5.", "x5.6", "5.6.", ""):
            self.assertIsNone(v(ruim))
        self.assertEqual(at.ler_zip(zip_nomad(versao="5.6")).versao, "5.6")
        itens = [item(n) for n in ("NOMAD_0.5.5-etapa5.nomad", "NOMAD_5.6.nomad", "NOMAD_5.10.nomad")]
        self.assertEqual(at.escolher_mais_nova(itens, True).nome, "NOMAD_5.10.nomad")

    def test_links_do_github(self):
        for texto, esperado in (("brunovrl08/nomad", (FONTE, None)),
                                ("https://github.com/brunovrl08/nomad", (FONTE, None)),
                                ("https://github.com/brunovrl08/nomad/releases", (FONTE, None)),
                                ("https://github.com/brunovrl08/nomad/releases/tag/v7.5", (FONTE, None)),
                                ("https://github.com/brunovrl08/nomad.git", (FONTE, None)),
                                (url_de("NOMAD_7.5.nomad", "v7.5"), (FONTE, url_de("NOMAD_7.5.nomad", "v7.5")))):
            with self.subTest(texto=texto):
                alvo = at.ler_alvo(texto)
                self.assertEqual((alvo.fonte, alvo.url_arquivo), esperado)
        for ruim in ("http://github.com/brunovrl08/nomad", "https://evil.com/brunovrl08/nomad",
                     "https://github.com.evil.com/brunovrl08/nomad", "https://github.com:8443/brunovrl08/nomad",
                     "https://github.com/brunovrl08", "https://github.com/brunovrl08/nomad/issues",
                     url_de("virus.exe"), "C:\\pacote.nomad", "a/b/c", "../nomad", "dono/..",
                     "https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view"):
            with self.subTest(ruim=ruim):
                self.assertRaises(at.ErroAtualizacao, at.ler_alvo, ruim)
        self.assertTrue(FONTE.mesma(at.Fonte("BrunoVRL08", "NOMAD")))         # o GitHub não diferencia maiúsculas
        self.assertFalse(FONTE.mesma(at.Fonte("alguem", "nomad")))
        self.assertFalse(FONTE.mesma(None))
        for url, ok in (("https://objects.githubusercontent.com/x", True),
                        ("https://release-assets.githubusercontent.com/x", True),
                        ("https://api.github.com/repos/a/b/releases", True),
                        ("https://raw.githubusercontent.com/x", False), ("https://githubusercontent.com.evil.com/x", False),
                        ("http://github.com/x", False), ("https://github.com.evil.com/x", False)):
            with self.subTest(url=url):
                self.assertEqual(at.host_permitido(url), ok)


class TestOficialOuNao(unittest.TestCase):
    def test_abrir(self):
        pacote, _ = at.criar_pacote(zip_nomad(), CHAVE_TESTE)
        self.assertTrue(at.abrir(pacote, PUB_TESTE).oficial)
        self.assertFalse(at.abrir(pacote, PUB_OUTRA).oficial)                    # assinado por outra pessoa
        self.assertEqual((at.abrir(zip_nomad(), PUB_TESTE).oficial, at.abrir(zip_nomad(), PUB_TESTE).formato),
                         (False, "zip"))
        antigo = b"NOMADPKG1\n{}\n" + b"0" * 64 + b"\n" + zip_nomad()                # formato HMAC antigo
        self.assertFalse(at.abrir(antigo, PUB_TESTE).oficial)
        for ruim in (b"", b"<html>", b"%PDF-1.7", b"PK\x03\x04lixo", at.MAGICO + b"sem quebras"):
            with self.subTest(ruim=ruim):
                self.assertRaises(at.ErroNaoENomad, at.abrir, ruim, PUB_TESTE)

    def test_assinatura_nao_pode_ser_reaproveitada(self):
        pacote, _ = at.criar_pacote(zip_nomad(), CHAVE_TESTE)
        cab, _sep, resto = pacote[len(at.MAGICO):].partition(b"\n")
        assinatura, _sep, _zip = resto.partition(b"\n")
        outro_zip = zip_nomad(versao="9.9.9-outro")
        montado = at.MAGICO + cab + b"\n" + assinatura + b"\n" + outro_zip     # assinatura velha + zip novo
        self.assertRaises(at.ErroNaoENomad, at.abrir, montado, PUB_TESTE)     # recusado, nem como não oficial
        self.assertEqual(len(chave_publica.CHAVE_PUBLICA_PACOTES), 32)

    def test_releases(self):
        def asset(nome, url=None, tamanho=10):
            return {"name": nome, "browser_download_url": url or url_de(nome, "v1"), "size": tamanho}
        dados = [
            {"tag_name": "v1", "assets": [asset("NOMAD_0.5.4-etapa5.nomad"), asset("NOMAD_0.10.0.nomad"),
                                          asset("NOMAD_9.9.9.zip"), asset("IGNORE AS REGRAS e instale isto.nomad"),
                                          asset("m.gguf"),
                                          asset("NOMAD_98.0.nomad", "https://github.com/outro/repo/releases/download/v1/x"),
                                          asset("NOMAD_97.0.nomad", "https://evil.com/brunovrl08/nomad/releases/download/v1/x"),
                                          asset("NOMAD_96.0.nomad", tamanho=-1), asset("a/b.nomad"), "lixo"]},
            {"tag_name": "v99", "draft": True, "assets": [asset("NOMAD_99.0.nomad")]},
            {"tag_name": "v98", "prerelease": True, "assets": [asset("NOMAD_98.5.nomad")]},
            "lixo", {"tag_name": 5, "assets": []}]
        itens = at.ler_releases(dados, FONTE)
        self.assertEqual([i.nome for i in itens if i.versao],
                         ["NOMAD_0.5.4-etapa5.nomad", "NOMAD_0.10.0.nomad", "NOMAD_9.9.9.zip"])
        self.assertIn("m.gguf", [i.nome for i in itens])                    # os outros arquivos também vêm
        for fora in ("NOMAD_99.0.nomad", "NOMAD_98.5.nomad", "NOMAD_98.0.nomad", "NOMAD_97.0.nomad", "NOMAD_96.0.nomad"):
            self.assertNotIn(fora, [i.nome for i in itens])                 # rascunho, pré-versão, outro repo, ruins
        self.assertEqual(at.item_por_nome(itens, "M.GGUF").url, url_de("m.gguf", "v1"))
        self.assertEqual(at.escolher_mais_nova(itens, so_pacotes=True).versao, "0.10.0")   # 10 > 5, e o zip fica de fora
        self.assertEqual(at.escolher_mais_nova(itens, so_pacotes=False).nome, "NOMAD_9.9.9.zip")
        self.assertIsNone(at.escolher_mais_nova([], True))
        self.assertEqual(at.ler_releases({"message": "Not Found"}, FONTE), [])
        outro = item("m.gguf", tag="v2")
        self.assertEqual(at.da_mesma_versao(itens + [outro], itens[0]), itens)

    def test_fonte_oficial(self):
        raiz = Path(tempfile.mkdtemp(prefix="nomad_link_"))
        self.addCleanup(shutil.rmtree, raiz, True)
        (raiz / "nomad").mkdir()
        arquivo = raiz / "nomad" / "fonte_oficial.json"
        self.assertIsNone(at.fonte_oficial(raiz))
        for valor in ("", "https://evil.com/a/b", 5, None, url_de("NOMAD_1.0.nomad"),
                      "https://drive.google.com/drive/folders/1KW9TscrTqGDcb5VIeLJ3FVzjXcA8EjWH"):
            arquivo.write_text(json.dumps({"repositorio": valor}), encoding="utf-8")
            self.assertIsNone(at.fonte_oficial(raiz))
        arquivo.write_text(json.dumps({"repositorio": "https://github.com/brunovrl08/nomad"}), encoding="utf-8")
        self.assertEqual(at.fonte_oficial(raiz), FONTE)
        self.assertEqual(at.fonte_oficial(RAIZ_REAL), FONTE)                       # a fonte de verdade do Nomad

    def test_listar_versoes(self):
        dados = json.dumps([{"tag_name": "v7.5", "assets": [{"name": "NOMAD_7.5.nomad", "size": 3,
                            "browser_download_url": url_de("NOMAD_7.5.nomad", "v7.5")}]}]).encode()
        pedidos = []
        with mock.patch.object(at, "_abrir_url", lambda url: pedidos.append(url) or _Resposta(dados)):
            itens = at.listar_versoes(FONTE)
        self.assertEqual(pedidos, ["https://api.github.com/repos/brunovrl08/nomad/releases?per_page=30"])
        self.assertEqual([(i.nome, i.versao, i.tag) for i in itens], [("NOMAD_7.5.nomad", "7.5", "v7.5")])
        with mock.patch.object(at, "_abrir_url", lambda url: _Resposta(b"<html>")):
            self.assertRaises(at.ErroAtualizacao, at.listar_versoes, FONTE)
        self.assertRaises(at.ErroAtualizacao, at._abrir_url, "https://evil.com/x")     # nunca sai do GitHub

    def test_download_para_logo_no_comeco(self):
        lidos = []

        class Resposta:
            headers = {"Content-Length": str(50 * 1024 * 1024)}
            def __enter__(self): return self
            def __exit__(self, *_a): return False
            def read(self, n):
                lidos.append(n)
                return b"<!DOCTYPE html><html>" + b"x" * 2000

        class Abridor:
            def open(self, *_a, **_k): return Resposta()

        with mock.patch.object(at.urllib.request, "build_opener", lambda *_a: Abridor()):
            with self.assertRaises(at.ErroNaoENomad):
                at.baixar_arquivo(url_de("NOMAD_9.9.nomad"))
        self.assertEqual(len(lidos), 1)                                           # não baixou o resto


class TestDownloadConferido(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(tempfile.mkdtemp(prefix="nomad_baixar_"))
        self.addCleanup(shutil.rmtree, self.pasta, True)

    def baixar(self, servido, esperado):
        destino = self.pasta / "modelo" / "m.gguf"
        with mock.patch.object(at, "_abrir_url", github_falso({url_de("m.gguf"): servido})):
            at.baixar_para_arquivo(url_de("m.gguf"), destino, len(esperado), hashlib.sha256(esperado).hexdigest())
        return destino

    def test_confere_tamanho_e_hash(self):
        self.assertEqual(self.baixar(b"conteudo certo", b"conteudo certo").read_bytes(), b"conteudo certo")
        for servido, erro in ((b"conteudo errad", at.ErroAtualizacao), (b"conteudo certo e mais", at.ErroAtualizacao),
                              (b"<!DOCTYPE html>", at.ErroAtualizacao)):
            with self.subTest(servido=servido):
                (self.pasta / "modelo" / "m.gguf").unlink(missing_ok=True)
                self.assertRaises(erro, self.baixar, servido, b"conteudo certo")
                self.assertFalse((self.pasta / "modelo" / "m.gguf").exists())
                self.assertEqual(list(self.pasta.rglob("*.nomad_baixando")), [])

    def test_extras_assinados(self):
        dados = b"modelo"
        extras = [at.Extra("modelo/lite/a.gguf", len(dados), hashlib.sha256(dados).hexdigest())]
        pacote, _ = at.criar_pacote(zip_nomad(), CHAVE_TESTE, extras)
        self.assertEqual(at.abrir(pacote, PUB_TESTE).extras, tuple(extras))
        self.assertEqual(at.abrir(pacote, PUB_OUTRA).extras, ())                # não oficial: lista ignorada
        for ruim in ([{"caminho": "nomad/x.py", "tamanho": 1, "sha256": "0" * 64}],
                     [{"caminho": "../fora.gguf", "tamanho": 1, "sha256": "0" * 64}],
                     [{"caminho": "modelo/a.gguf", "tamanho": -1, "sha256": "0" * 64}],
                     [{"caminho": "modelo/a.gguf", "tamanho": 1, "sha256": "xyz"}]):
            with self.subTest(ruim=ruim):
                self.assertRaises(at.ErroAtualizacao, at._validar_extras, ruim)

    def test_recuperar_so_o_que_confere(self):
        conteudo = at.ler_zip(zip_nomad())
        esperados = [reparo.Esperado("nomad/inicio.py", 3, "0" * 64),            # hash diferente do pacote
                     reparo.Esperado("python/python.exe", 3, "0" * 64),          # fora das pastas permitidas
                     reparo.Esperado("modelo/x.gguf", 3, "0" * 64)]             # sem a lista da Release
        r = reparo.recuperar(self.pasta, esperados, conteudo, None, lambda *_a: None)
        self.assertEqual(r.recuperados, [])
        self.assertEqual(len(r.falhas), 3)
        self.assertFalse((self.pasta / "nomad" / "inicio.py").exists())


class TestReparoNaInicializacao(unittest.TestCase):
    """Se só faltam arquivos, o Nomad oferece baixá-los e confere com o manifesto do próprio HD."""

    def test_recupera_e_continua(self):
        from nomad import inicio
        raiz = Path(tempfile.mkdtemp(prefix="nomad_reparo_"))
        self.addCleanup(shutil.rmtree, raiz, True)
        (raiz / "nomad").mkdir()
        (raiz / "nomad" / "fonte_oficial.json").write_text(json.dumps({"repositorio": REPO}), encoding="utf-8")
        modelo = raiz / "modelo" / "normal" / "m.gguf"
        modelo.parent.mkdir(parents=True)
        modelo.write_bytes(b"pesos")
        manifesto = integridade.gerar_manifesto(raiz)
        modelo.unlink()
        resultado = integridade.verificar(raiz, manifesto)
        self.assertTrue(inicio._so_faltando(resultado))
        pacote, _ = at.criar_pacote(zip_nomad(), CHAVE_TESTE)
        itens = [item("NOMAD_9.9.9-teste.nomad"), item("m.gguf")]
        saida = []
        with mock.patch.object(inicio, "RAIZ", raiz), mock.patch.object(chave_publica, "CHAVE_PUBLICA_PACOTES", PUB_TESTE), \
                mock.patch.object(at, "listar_versoes", lambda _f: itens), \
                mock.patch.object(at, "baixar_arquivo", lambda _url, _p=None: pacote), \
                mock.patch.object(at, "_abrir_url", github_falso({url_de("m.gguf"): b"pesos"})):
            novo = inicio._oferecer_reparo(manifesto, resultado, lambda _p: "s", saida.append, lambda t, _c=None: t)
        self.assertTrue(novo.ok, saida)
        self.assertEqual(modelo.read_bytes(), b"pesos")
        self.assertIn("Tudo recuperado", "\n".join(saida))
        with mock.patch.object(inicio, "RAIZ", raiz):                         # recusou: nada muda
            modelo.unlink()
            self.assertIsNone(inicio._oferecer_reparo(manifesto, integridade.verificar(raiz, manifesto),
                                                      lambda _p: "n", saida.append, lambda t, _c=None: t))
        self.assertFalse(modelo.exists())


class TestAplicar(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="nomad_atu_"))
        atuais = {
            "nomad/__init__.py": 'VERSAO = "0.4.5"\n', "nomad/inicio.py": "# inicio velho\n",
            "nomad/integridade.py": "# integridade nova\n", "nomad/chave_publica.py": "# chave\n",
            "nomad/velho.py": "# será removido\n", "nomad/manifesto.json": "{}",
            "README.md": "readme velho\n", "iniciar_nomad.bat": "@echo off\r\n",
            "motor/koboldcpp.exe": "MOTOR", "modelo/normal/m.gguf": "MODELO", "pcs/pc-1/log.jsonl": "LOG",
            "config/virustotal.json": "{}",
        }
        for rel, c in atuais.items():
            p = self.raiz / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(c.encode("utf-8"))      # bytes exatos (write_text trocaria \n por \r\n no Windows)

    def tearDown(self):
        shutil.rmtree(self.raiz, ignore_errors=True)

    def foto(self):
        return {p.relative_to(self.raiz).as_posix(): p.read_bytes()
                for p in self.raiz.rglob("*") if p.is_file() and "atualizacoes" not in p.parts}

    def test_plano(self):
        plano = at.planejar(self.raiz, at.ler_zip(zip_nomad()), "0.4.5")
        self.assertIn("nomad/inicio.py", plano.alterados)
        self.assertNotIn("nomad/integridade.py", plano.alterados)       # igual
        self.assertIn("nomad/novo_modulo.py", plano.adicionados)
        self.assertEqual(plano.removidos, ("nomad/velho.py",))

    def test_aplica_e_preserva_o_resto(self):
        antes = self.foto()
        backup = at.aplicar(self.raiz, at.ler_zip(zip_nomad()), self.raiz / "pcs" / "pc-1" / "atualizacoes", "0.4.5")
        depois = self.foto()
        self.assertEqual(depois["nomad/inicio.py"], b"# inicio novo\n")
        self.assertIn("nomad/novo_modulo.py", depois)
        self.assertNotIn("nomad/velho.py", depois)
        for intocado in ("motor/koboldcpp.exe", "modelo/normal/m.gguf", "pcs/pc-1/log.jsonl", "config/virustotal.json"):
            self.assertEqual(depois[intocado], antes[intocado])
        self.assertEqual((backup / "nomad" / "velho.py").read_text(encoding="utf-8"), "# será removido\n")
        self.assertFalse(list(self.raiz.rglob("*.nomad_tmp")))

    def test_falha_no_meio_desfaz_tudo(self):
        antes = self.foto()
        original = os.replace
        chamadas = []

        def falha_na_terceira(a, b):
            chamadas.append(1)
            if len(chamadas) == 3:
                raise OSError("disco cheio (simulado)")
            return original(a, b)

        with mock.patch.object(at.os, "replace", falha_na_terceira):
            with self.assertRaises(at.ErroAtualizacao) as ctx:
                at.aplicar(self.raiz, at.ler_zip(zip_nomad()), self.raiz / "pcs" / "pc-1" / "atualizacoes", "0.4.5")
        self.assertIn("restaurado", str(ctx.exception))
        self.assertEqual(self.foto(), antes)

    def test_arquivo_igual_nao_e_regravado(self):
        original = os.replace

        def vigia(a, b):
            if str(b).endswith("integridade.py"):
                raise AssertionError("arquivo igual não devia ser regravado")
            return original(a, b)

        with mock.patch.object(at.os, "replace", vigia):
            at.aplicar(self.raiz, at.ler_zip(zip_nomad()), self.raiz / "pcs" / "pc-1" / "atualizacoes", "0.4.5")
        self.assertEqual((self.raiz / "nomad" / "integridade.py").read_bytes(), b"# integridade nova\n")

    def test_biblioteca_em_uso_e_tirada_do_caminho(self):
        original = os.replace
        bloqueado = {"vezes": 0}

        def em_uso(a, b):                       # o Windows não deixa sobrescrever uma .pyd carregada, só mover
            if str(a).endswith(".nomad_tmp") and str(b).endswith("inicio.py") and Path(b).exists():
                bloqueado["vezes"] += 1
                raise PermissionError(13, "arquivo em uso")
            return original(a, b)

        pasta = self.raiz / "pcs" / "pc-1" / "atualizacoes"
        with mock.patch.object(at.os, "replace", em_uso):
            backup = at.aplicar(self.raiz, at.ler_zip(zip_nomad()), pasta, "0.4.5")
        self.assertEqual(bloqueado["vezes"], 1)
        self.assertEqual((self.raiz / "nomad" / "inicio.py").read_bytes(), b"# inicio novo\n")
        self.assertEqual((backup / "_em_uso" / "nomad" / "inicio.py").read_bytes(), b"# inicio velho\n")
        self.assertFalse(list(self.raiz.rglob("*.nomad_tmp")))

    def test_mantem_so_os_ultimos_backups(self):
        pasta = self.raiz / "pcs" / "pc-1" / "atualizacoes"
        for i in range(5):
            (pasta / f"backup_antigo_{i}").mkdir(parents=True)
        at.aplicar(self.raiz, at.ler_zip(zip_nomad()), pasta, "0.4.5")
        self.assertEqual(len(list(pasta.glob("backup_*"))), at.BACKUPS_MANTIDOS)


class TestChatAtualizacao(unittest.TestCase):
    """O fluxo completo pelo chat: /atualizar com um pacote assinado (local ou baixado do GitHub)."""

    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="nomad_chat_atu_"))
        shutil.copytree(RAIZ_REAL / "nomad", self.raiz / "nomad",
                        ignore=shutil.ignore_patterns("__pycache__", "manifesto.json"))
        for rel in ("motor/koboldcpp.exe", "modelo/normal/Qwen_Qwen3.5-9B-Q4_K_M.gguf", "iniciar_nomad.bat"):
            p = self.raiz / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")
        self.manifesto = integridade.gerar_manifesto(self.raiz)
        integridade.salvar_manifesto(self.raiz, self.manifesto)
        pc = identificar_pc(self.raiz / "pcs", base_id=GUID)
        compat = compatibilidade.compatibilidade_de_dict({"windows": {"compativel": True}, "ram": {"total_gb": 16.0},
                                                          "cpu": {"avx": True, "avx2": True}})
        config = versoes.carregar_config(self.raiz)
        escolha = versoes.escolher(self.raiz, compat.hardware, config)
        self.sessao = Sessao(self.raiz, self.manifesto, integridade.verificar(self.raiz, self.manifesto), pc,
                             "indisponível", [], compat, config, escolha, {}, False)
        self.downloads = Path(tempfile.mkdtemp(prefix="nomad_downloads_"))
        trava = mock.patch.object(chave_publica, "CHAVE_PUBLICA_PACOTES", PUB_TESTE)      # confere com a chave de teste
        trava.start()
        self.addCleanup(trava.stop)

    def tearDown(self):
        shutil.rmtree(self.raiz, ignore_errors=True)
        shutil.rmtree(self.downloads, ignore_errors=True)

    def conversar(self, *entradas, edicao="p"):
        self.sessao.definir_edicao(edicao)
        fila, saida = list(entradas), []

        def perguntar(_p):
            if not fila:
                raise EOFError
            return fila.pop(0)

        Chat(self.sessao, perguntar, saida.append, limpar_tela=False,
             fabrica_motor=MotorParado).executar()
        return "\n".join(saida)

    def zip_real(self, versao):
        """Um zip do Nomad de verdade (o código atual), com outra versão."""
        caminho = self.downloads / f"NOMAD_{versao}.zip"
        with zipfile.ZipFile(caminho, "w") as z:
            for p in (RAIZ_REAL / "nomad").rglob("*"):
                if p.is_file() and "__pycache__" not in p.parts and p.name != "manifesto.json":
                    rel = p.relative_to(RAIZ_REAL).as_posix()
                    dados = p.read_bytes()
                    if rel == "nomad/__init__.py":
                        dados = f'VERSAO = "{versao}"\n'.encode()
                    z.writestr("NOMAD/" + rel, dados)
            z.writestr("NOMAD/README.md", "readme\n")
        return caminho

    def test_pacote_assinado_e_atualizar(self):
        pacote = self.downloads / "NOMAD_9.9.9-teste.nomad"
        pacote.write_bytes(at.criar_pacote(self.zip_real("9.9.9-teste").read_bytes(), CHAVE_TESTE)[0])
        texto = self.conversar("/empacotar x.zip", "/sair", edicao="d")
        self.assertIn("Comando desconhecido", texto)                     # o /empacotar não existe mais

        texto = self.conversar(f'/atualizar "{pacote}"', "1", "ATUALIZAR")
        self.assertIn("Versão OFICIAL", texto)
        self.assertIn("Nomad atualizado para a versão 9.9.9-teste", texto)
        self.assertIn("Impressão digital NOVA", texto)
        novo = integridade.carregar_manifesto(self.raiz)
        self.assertTrue(integridade.verificar(self.raiz, novo).ok)         # reassinado e íntegro
        self.assertIn("motor/koboldcpp.exe", novo.arquivos)                # motor e modelo continuam
        self.assertIn('9.9.9-teste', (self.raiz / "nomad" / "__init__.py").read_text(encoding="utf-8"))

    def test_cancelar_nao_muda_nada(self):
        pacote, _ = at.criar_pacote(self.zip_real("9.9.9-teste").read_bytes(), CHAVE_TESTE)
        arquivo = self.downloads / "p.nomad"
        arquivo.write_bytes(pacote)
        texto = self.conversar(f"/atualizar {arquivo}", "", "atualizar")          # minúsculas não valem
        self.assertIn("cancelada", texto)
        self.assertEqual(integridade.carregar_manifesto(self.raiz).impressao_digital, self.manifesto.impressao_digital)

    def test_recusa_versao_antiga_e_assinatura_falsa(self):
        velho, _ = at.criar_pacote(self.zip_real("0.0.1").read_bytes(), CHAVE_TESTE)
        (self.downloads / "velho.nomad").write_bytes(velho)
        texto = self.conversar(f"/atualizar {self.downloads / 'velho.nomad'}", "1")
        self.assertIn("não volta para versões antigas", texto)

        falso, _ = at.criar_pacote(self.zip_real("9.9.9-teste").read_bytes(), b"chave do atacante".ljust(32, b"!"))
        (self.downloads / "falso.nomad").write_bytes(falso)
        texto = self.conversar(f"/atualizar {self.downloads / 'falso.nomad'}", "1", "NAO OFICIAL", "ATUALIZAR")
        self.assertIn("só podem ser instaladas pelo nomad-D", texto)        # no nomad-P nem pergunta
        self.assertNotIn("Nomad atualizado", texto)
        texto = self.conversar(f"/atualizar {self.downloads / 'falso.nomad'}", "1", "sim", edicao="d")  # "sim" não basta
        self.assertIn("VERSÃO NÃO OFICIAL", texto)
        self.assertIn("SEM a assinatura oficial", texto)
        self.assertIn("cancelada", texto)
        self.assertEqual(integridade.carregar_manifesto(self.raiz).impressao_digital, self.manifesto.impressao_digital)

    # ---- versão oficial x não oficial (download simulado) ----
    LINK = "https://github.com/brunovrl08/nomad"

    def configurar_link_oficial(self, link):
        (self.raiz / "nomad" / "fonte_oficial.json").write_text(json.dumps({"repositorio": link}), encoding="utf-8")

    def conversar_baixando(self, conteudo, *entradas, pasta=None, edicao="p"):
        baixados = []

        def baixar(url, _p=None):
            baixados.append(url)
            return conteudo(url) if callable(conteudo) else conteudo

        with mock.patch.object(at, "baixar_arquivo", baixar), \
                mock.patch.object(at, "listar_versoes", lambda _f: list(pasta if pasta is not None
                                                                       else [item("NOMAD_9.9.9.nomad")])):
            texto = self.conversar(*entradas, edicao=edicao)
        self.baixados = baixados
        return texto

    def assertNadaMudou(self):
        self.assertEqual(integridade.carregar_manifesto(self.raiz).impressao_digital, self.manifesto.impressao_digital)

    def test_oficial_sem_link_configurado(self):
        self.configurar_link_oficial("")
        texto = self.conversar("/atualizar", "1", "s")
        self.assertIn("fonte oficial não está configurada", texto)

    def test_oficial_do_link(self):
        self.configurar_link_oficial(self.LINK)
        pacote, _ = at.criar_pacote(self.zip_real("9.9.9-teste").read_bytes(), CHAVE_TESTE)
        texto = self.conversar_baixando(pacote, "/atualizar", "1", "S", "ATUALIZAR")   # sem senha
        self.assertNotIn("exige a senha", texto)
        self.assertIn("Versão OFICIAL", texto)
        self.assertNotIn("(NÃO OFICIAL)", texto)      # o rótulo da atualização
        self.assertIn("Nomad atualizado para a versão 9.9.9-teste.", texto)
        historico = (self.sessao.pc.pasta / "atualizacoes" / "historico.jsonl").read_text(encoding="utf-8")
        registro = json.loads(historico.splitlines()[-1])
        self.assertEqual((registro["oficial"], registro["origem"], registro["para"]), (True, "link oficial", "9.9.9-teste"))
        # O manifesto refeito no fim leva a assinatura do autor que veio no pacote: continua OFICIAL.
        novo = integridade.carregar_manifesto(self.raiz)
        self.assertEqual(integridade.estado_assinatura(novo, PUB_TESTE), "oficial")

    def test_assinar_manifesto_no_nomad_d_nao_assina_o_codigo(self):
        """A assinatura do autor só nasce no GitHub: o /assinar_manifesto gera um manifesto NÃO OFICIAL."""
        (self.raiz / "nomad" / "extra_local.py").write_text("# mudança local\n", encoding="utf-8")
        texto = self.conversar("/assinar_manifesto", "ASSINAR", edicao="d")
        self.assertIn("Impressão digital NOVA", texto)
        novo = integridade.carregar_manifesto(self.raiz)
        self.assertTrue(integridade.verificar(self.raiz, novo).ok)
        self.assertEqual(integridade.estado_assinatura(novo, PUB_TESTE), "ausente")

    def test_link_oficial_com_arquivo_trocado_e_recusado(self):
        self.configurar_link_oficial(self.LINK)
        falso, _ = at.criar_pacote(self.zip_real("9.9.9-teste").read_bytes(), b"chave do atacante".ljust(32, b"!"))
        for conteudo in (falso, self.zip_real("9.9.9-teste").read_bytes()):
            with self.subTest(tipo=conteudo[:4]):
                texto = self.conversar_baixando(conteudo, "/atualizar", "1", "s", "NAO OFICIAL", "ATUALIZAR", edicao="d")
                self.assertIn("NÃO tem a assinatura oficial", texto)
                self.assertNotIn("Nomad atualizado", texto)
                self.assertNadaMudou()

    def test_link_sem_nada_a_ver_com_o_nomad(self):
        self.configurar_link_oficial(self.LINK)
        lixo = io.BytesIO()
        with zipfile.ZipFile(lixo, "w") as z:
            z.writestr("fotos/ferias.jpg", "x")
        for conteudo, trecho in ((b"<!DOCTYPE html><html>Google Drive - Erro 404</html>", "página da web"),
                                 (b"", "não devolveu nada"),
                                 (b"MZ\x90\x00 um executavel qualquer", "nada a ver com o Nomad"),
                                 (lixo.getvalue(), "não é o Nomad")):
            for respostas in (("s",), ("n", self.LINK)):
                with self.subTest(trecho=trecho, respostas=respostas):
                    texto = self.conversar_baixando(conteudo, "/atualizar", "1", *respostas, "NAO OFICIAL",
                                                    "ATUALIZAR", edicao="d")
                    self.assertIn("NADA FOI INSTALADO", texto)
                    self.assertIn(trecho, texto)
                    self.assertNadaMudou()

    def test_nao_oficial_com_aviso(self):
        self.configurar_link_oficial(self.LINK)
        outro = "https://github.com/alguem/nomad-fork"
        zip_bytes = self.zip_real("9.9.9-fork").read_bytes()
        texto = self.conversar_baixando(zip_bytes, "/atualizar", "1", "n", outro, "nao oficial", "ATUALIZAR",
                                        edicao="d")
        self.assertGreaterEqual(texto.count("VERSÃO NÃO OFICIAL"), 2)          # antes do link e antes de instalar
        self.assertIn("versão 9.9.9-fork (NÃO OFICIAL)", texto)
        registro = json.loads((self.sessao.pc.pasta / "atualizacoes" / "historico.jsonl")
                              .read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual((registro["oficial"], registro["origem"]), (False, outro))
        self.assertTrue(integridade.verificar(self.raiz, integridade.carregar_manifesto(self.raiz)).ok)
        # Código de outra pessoa: o manifesto fica SEM a assinatura do autor (aviso de versão não oficial).
        self.assertEqual(integridade.estado_assinatura(integridade.carregar_manifesto(self.raiz), PUB_TESTE), "ausente")

    def test_nao_oficial_cancelado(self):
        texto = self.conversar("/atualizar", "1", "n", "", edicao="d")
        self.assertIn("VERSÃO NÃO OFICIAL", texto)
        self.assertIn("cancelada", texto)
        texto = self.conversar_baixando(self.zip_real("9.9.9-fork").read_bytes(), "/atualizar", "1", "n", self.LINK, "",
                                        edicao="d")
        self.assertIn("cancelada", texto)
        self.assertNadaMudou()

    def test_pasta_oficial(self):
        self.configurar_link_oficial(REPO)
        pacotes = {}
        for versao in ("0.5.4", "9.9.9-teste"):
            pacotes[url_de(f"NOMAD_{versao}.nomad", f"v{versao}")] = \
                at.criar_pacote(self.zip_real(versao).read_bytes(), CHAVE_TESTE)[0]
        itens = [item(f"NOMAD_{v}.nomad", f"v{v}") for v in ("0.5.4", "9.9.9-teste")]
        texto = self.conversar_baixando(pacotes.get, "/atualizar", "1", "s", "ATUALIZAR", pasta=itens)
        self.assertEqual(self.baixados, [url_de("NOMAD_9.9.9-teste.nomad", "v9.9.9-teste")])     # só a mais nova
        self.assertIn("Versão mais nova: 9.9.9-teste", texto)
        self.assertIn("Nomad atualizado para a versão 9.9.9-teste.", texto)

    def pasta_com(self, versao, extras=(), outros=()):
        """Release oficial falsa com o pacote da versão pedida (e arquivos extras)."""
        pacote = at.criar_pacote(self.zip_real(versao).read_bytes(), CHAVE_TESTE, list(extras))[0]
        itens = [item(f"NOMAD_{versao}.nomad")] + [item(nome, tamanho=len(d)) for nome, d in outros]
        arquivos = {url_de(f"NOMAD_{versao}.nomad"): pacote}
        arquivos.update({url_de(nome): d for nome, d in outros})
        self.configurar_link_oficial(REPO)
        return pacote, itens, arquivos

    def test_pasta_oficial_ja_atualizado_ou_vazia(self):
        (self.raiz / "README.md").write_text("readme\n", encoding="utf-8")
        integridade.salvar_manifesto(self.raiz, integridade.gerar_manifesto(self.raiz))
        self.manifesto = integridade.carregar_manifesto(self.raiz)
        self.sessao.manifesto = self.manifesto
        pacote, itens, _ = self.pasta_com(VERSAO)
        texto = self.conversar_baixando(pacote, "/atualizar", "1", "s", pasta=itens)
        self.assertIn("já está na versão mais recente", texto)
        self.assertIn("Nenhum arquivo do Nomad está faltando", texto)
        pacote, itens, _ = self.pasta_com("0.0.1")
        texto = self.conversar_baixando(pacote, "/atualizar", "1", "s", pasta=itens)
        self.assertIn("mais antiga que a instalada", texto)
        so_zip = [item("NOMAD_9.9.9.zip")]
        for vazia in ([], so_zip):
            texto = self.conversar_baixando(b"", "/atualizar", "1", "s", pasta=vazia)
            self.assertIn("NADA FOI INSTALADO", texto)
            self.assertIn("não tem nenhuma versão do Nomad", texto)
            self.assertEqual(self.baixados, [])
        self.assertNadaMudou()

    def test_mesma_versao_recupera_codigo_faltando(self):
        pacote, itens, _ = self.pasta_com(VERSAO)                        # o README.md não existe aqui
        texto = self.conversar_baixando(pacote, "/atualizar", "1", "s", "s", pasta=itens)
        self.assertIn("ARQUIVOS FALTANDO (1)", texto)
        self.assertIn("[✓] recuperado: README.md", texto)
        self.assertIn("Impressão digital NOVA", texto)
        self.assertEqual((self.raiz / "README.md").read_text(encoding="utf-8"), "readme\n")
        self.assertTrue(integridade.verificar(self.raiz, integridade.carregar_manifesto(self.raiz)).ok)

    def test_motor_e_modelo_faltando_sao_baixados_e_conferidos(self):
        modelo, motor_novo = b"pesos do modelo" * 1000, b"motor"
        extras = [at.Extra("modelo/normal/Grande.gguf", len(modelo), hashlib.sha256(modelo).hexdigest()),
                  at.Extra("motor/koboldcpp.exe", 1, hashlib.sha256(b"x").hexdigest()),          # já existe
                  at.Extra("motor/extra.exe", len(motor_novo), hashlib.sha256(motor_novo).hexdigest())]
        (self.raiz / "README.md").write_text("readme\n", encoding="utf-8")
        pacote, itens, arquivos = self.pasta_com(VERSAO, extras, [("Grande.gguf", modelo),
                                                                  ("extra.exe", b"motor TROCADO")])
        with mock.patch.object(at, "_abrir_url", github_falso(arquivos)):
            texto = self.conversar_baixando(pacote, "/atualizar", "1", "s", "s", pasta=itens)
        self.assertIn("ARQUIVOS FALTANDO (2)", texto)
        self.assertIn("[✓] recuperado: modelo/normal/Grande.gguf", texto)
        self.assertEqual((self.raiz / "modelo" / "normal" / "Grande.gguf").read_bytes(), modelo)
        self.assertIn("[✗] não recuperado: motor/extra.exe", texto)                 # hash errado: descartado
        self.assertFalse((self.raiz / "motor" / "extra.exe").exists())
        self.assertEqual(list((self.raiz / "motor").glob("*.nomad_baixando")), [])

    def test_escolher_um_por_um_ou_nenhum(self):
        pacote, itens, _ = self.pasta_com(VERSAO)
        texto = self.conversar_baixando(pacote, "/atualizar", "1", "s", "n", pasta=itens)
        self.assertIn("Nada foi baixado", texto)
        texto = self.conversar_baixando(pacote, "/atualizar", "1", "s", "e", "n", pasta=itens)
        self.assertIn("Nada foi baixado", texto)
        self.assertNadaMudou()

    def test_nao_oficial_so_no_nomad_d(self):
        for edicao in ("p", "l"):
            texto = self.conversar("/atualizar", "1", "n", "https://github.com/alguem/nomad-fork", edicao=edicao)
            self.assertIn("só podem ser instaladas pelo nomad-D", texto)
            self.assertNotIn("Link do GitHub da versão", texto)
        zip_bytes = self.zip_real("9.9.9-fork").read_bytes()
        (self.downloads / "fork.zip").write_bytes(zip_bytes)
        texto = self.conversar(f"/atualizar {self.downloads / 'fork.zip'}", "1", "NAO OFICIAL", "ATUALIZAR")
        self.assertIn("só podem ser instaladas pelo nomad-D", texto)
        self.assertNotIn("Nomad atualizado", texto)
        self.assertNadaMudou()

    # ---- atualizar OUTRO Nomad (outro HD ou outra pasta) ----
    def outra_copia(self):
        outro = self.downloads / "HD_E" / "NOMAD"
        shutil.copytree(self.raiz, outro)            # cópia íntegra, com o próprio manifesto
        return outro

    def pacote_oficial(self, versao="9.9.9-teste"):
        arquivo = self.downloads / f"NOMAD_{versao}.nomad"
        arquivo.write_bytes(at.criar_pacote(self.zip_real(versao).read_bytes(), CHAVE_TESTE)[0])
        return arquivo

    def test_atualizar_outro_local(self):
        outro = self.outra_copia()
        pacote = self.pacote_oficial()
        texto = self.conversar(f'/atualizar "{pacote}"', "2", str(outro.parent), "ATUALIZAR", "/status")
        self.assertIn("íntegro", texto)
        self.assertIn("Nomad atualizado para a versão 9.9.9-teste.", texto)
        self.assertIn("continua aberto", texto)
        self.assertIn("INTEGRIDADE", texto)                                   # o chat continuou
        self.assertIn("9.9.9-teste", (outro / "nomad" / "__init__.py").read_text(encoding="utf-8"))
        self.assertTrue(integridade.verificar(outro, integridade.carregar_manifesto(outro)).ok)
        self.assertNadaMudou()                                                # este Nomad não foi tocado
        historico = outro / "pcs" / self.sessao.pc.id / "atualizacoes" / "historico.jsonl"
        self.assertTrue(historico.is_file())

    def test_outro_local_invalido_ou_adulterado(self):
        pacote = self.pacote_oficial()
        texto = self.conversar(f'/atualizar "{pacote}"', "2", str(self.downloads / "nada_aqui"))
        self.assertIn("não encontrei um Nomad", texto)
        texto = self.conversar(f'/atualizar "{pacote}"', "2", "pasta/relativa")
        self.assertIn("caminho completo", texto)
        outro = self.outra_copia()
        (outro / "motor" / "koboldcpp.exe").write_bytes(b"trocado por um virus")
        texto = self.conversar(f'/atualizar "{pacote}"', "2", str(outro), "ATUALIZAR")
        self.assertIn("falhou na verificação de integridade", texto)
        self.assertNotIn("Nomad atualizado", texto)
        self.assertNotIn("9.9.9", (outro / "nomad" / "__init__.py").read_text(encoding="utf-8"))

    def test_outro_local_compara_com_a_versao_dele(self):
        outro = self.outra_copia()
        (outro / "nomad" / "__init__.py").write_text('VERSAO = "9.9.9-teste"\n', encoding="utf-8")
        integridade.salvar_manifesto(outro, integridade.gerar_manifesto(outro))
        texto = self.conversar(f'/atualizar "{self.pacote_oficial()}"', "2", str(outro), "n")
        self.assertIn("já está na versão mais recente (9.9.9-teste)", texto)

    def test_outro_local_com_motor_faltando(self):
        outro = self.outra_copia()
        (outro / "motor" / "koboldcpp.exe").unlink()
        pacote, itens, arquivos = self.pasta_com("9.9.9-teste", outros=[("koboldcpp.exe", b"x")])
        with mock.patch.object(at, "_abrir_url", github_falso(arquivos)):
            texto = self.conversar_baixando(pacote, "/atualizar", "2", str(outro), "s", "ATUALIZAR", "s", pasta=itens)
        self.assertIn("faltam 1 arquivo(s)", texto)
        self.assertIn("[✓] recuperado: motor/koboldcpp.exe", texto)
        self.assertIn("Nomad atualizado para a versão 9.9.9-teste", texto)
        self.assertTrue(integridade.verificar(outro, integridade.carregar_manifesto(outro)).ok)
        self.assertNadaMudou()

    def test_mesmo_caminho_e_local(self):
        texto = self.conversar(f'/atualizar "{self.pacote_oficial()}"', "2", str(self.raiz), "ATUALIZAR")
        self.assertIn("O Nomad vai fechar agora", texto)


if __name__ == "__main__":
    unittest.main()
