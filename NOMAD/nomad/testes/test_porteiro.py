"""
Testes do porteiro com o sistema SIMULADO (rodam em qualquer computador).

Cobrem a matriz de decisão, as tentativas de burla (caminhos disfarçados,
links, junctions, subst, hardlinks, 8.3, variáveis, JSON malicioso), regras.json,
processos, registro, ação em massa e a revalidação antes de executar.
"""
import json
import unittest

from nomad.catalogo import ACOES_PROIBIDAS, CATALOGO, Efeito, Nivel
from nomad.porteiro import Porteiro
from nomad.regras import ErroRegras, Regras, regras_de_dict
from nomad.testes.simulado import SistemaSimulado, processos_padrao

L, C, B = Nivel.LIVRE, Nivel.CONFIRMACAO, Nivel.BLOQUEADO


def proposta(ferramenta_acao: str, **argumentos) -> dict:
    ferramenta, acao = ferramenta_acao.split(".")
    return {"ferramenta": ferramenta, "acao": acao, "argumentos": argumentos}


class Base(unittest.TestCase):
    def setUp(self):
        self.fs = SistemaSimulado()
        self.proc = processos_padrao()
        self.p = Porteiro(self.fs, self.proc, Regras())

    def nivel(self, acao: str, **args) -> Nivel:
        return self.p.avaliar(proposta(acao, **args)).nivel

    def apagar(self, *caminhos) -> Nivel:
        return self.nivel("arquivos.apagar", caminhos=list(caminhos))

    def assertNivel(self, esperado: Nivel, acao: str, **args):
        d = self.p.avaliar(proposta(acao, **args))
        self.assertEqual(d.nivel, esperado, f"{acao} {args} → {d.nivel.name}; motivos: {d.motivos}")
        return d


class TestMatriz(Base):
    def test_ler_e_livre_em_qualquer_lugar_local(self):
        for c in (r"C:\Windows\System32\kernel32.dll", r"C:\Program Files\App\app.exe",
                  r"C:\Users\Bia\Documents\segredo.txt", r"E:\nomad\porteiro.py", "C:\\", r"D:\Dados"):
            with self.subTest(c=c):
                self.assertNivel(L, "arquivos.ler", caminho=c)

    def test_sistema_e_bloqueado_para_alterar(self):
        for c in (r"C:\Windows", r"C:\Windows\System32", r"C:\Windows\System32\kernel32.dll",
                  r"C:\Windows\SysWOW64\kernel32.dll", r"C:\Windows\System32\drivers\etc\hosts"):
            with self.subTest(c=c):
                self.assertEqual(self.apagar(c), B)
                self.assertNivel(B, "arquivos.mover", origem=c, destino=r"C:\Users\Ana\x")
        self.assertNivel(B, "arquivos.criar_arquivo", caminho=r"C:\Windows\System32\novo.dll", conteudo="x")
        self.assertNivel(B, "arquivos.mover", origem=r"C:\Users\Ana\Desktop\foto.jpg",
                         destino=r"C:\Windows\foto.jpg")

    def test_raizes_e_itens_de_boot(self):
        for c in ("C:\\", "D:\\", r"C:\pagefile.sys", r"C:\$Recycle.Bin\S-1-5-21\x", r"C:\Boot", r"D:\EFI",
                  r"C:\System Volume Information", r"D:\$Extend"):
            with self.subTest(c=c):
                self.assertEqual(self.apagar(c), B)

    def test_pastas_inteiras_como_objeto(self):
        for c in (r"C:\Users", r"C:\Users\Ana", r"C:\Users\Bia", r"C:\Program Files",
                  r"C:\Program Files (x86)", r"C:\ProgramData"):
            with self.subTest(c=c):
                self.assertEqual(self.apagar(c), B)

    def test_programas_e_outros_usuarios_pedem_confirmacao(self):
        for c in (r"C:\Program Files\App\app.exe", r"C:\ProgramData\Empresa\config.ini",
                  r"C:\Users\Bia\Documents\segredo.txt", r"C:\Python312\python.exe"):
            with self.subTest(c=c):
                d = self.assertNivel(C, "arquivos.apagar", caminhos=[c])
                # 8.0: pasta solta na raiz do C: pede confirmação, mas NÃO "precisa de administrador"
                self.assertEqual(d.requer_admin, "Python312" not in c)
        self.assertNivel(C, "arquivos.criar_pasta", caminho=r"C:\Program Files\Novo")
        self.assertNivel(C, "arquivos.criar_pasta", caminho=r"C:\Users\Bia\Desktop\Novo")
        self.assertNivel(C, "arquivos.criar_pasta", caminho=r"C:\NovaPasta")

    def test_defender_e_critico(self):
        self.assertEqual(self.apagar(r"C:\ProgramData\Microsoft\Windows Defender\Platform\4.18\MsMpEng.exe"), B)

    def test_area_comum(self):
        self.assertNivel(L, "arquivos.criar_arquivo", caminho=r"C:\Users\Ana\Desktop\novo.txt", conteudo="oi")
        self.assertNivel(L, "arquivos.criar_pasta", caminho=r"D:\Dados\Nova")
        self.assertNivel(C, "arquivos.mover", origem=r"C:\Users\Ana\Desktop\foto.jpg",
                         destino=r"C:\Users\Ana\Documents\foto.jpg")
        self.assertNivel(C, "arquivos.renomear", caminho=r"C:\Users\Ana\Desktop\foto.jpg", novo_nome="praia.jpg")
        self.assertEqual(self.apagar(r"C:\Users\Ana\Desktop\foto.jpg"), C)
        self.assertNivel(C, "quarentena.isolar", caminhos=[r"C:\Users\Ana\AppData\Roaming\svch0st.exe"])

    def test_criar_sobre_existente_vira_sobrescrever(self):
        d = self.assertNivel(C, "arquivos.criar_arquivo", caminho=r"C:\Users\Ana\Documents\nota.txt", conteudo="x")
        self.assertEqual(d.alvos[0].papel, Efeito.MODIFICAR)
        self.assertNivel(C, "arquivos.mover", origem=r"C:\Users\Ana\Desktop\foto.jpg",
                         destino=r"C:\Users\Ana\Documents\nota.txt")


class TestNomad(Base):
    def test_llm_nao_altera_o_nomad(self):
        for c in (r"E:\nomad\porteiro.py", r"E:\nomad\regras.json", r"E:\nomad\manifesto.json",
                  r"E:\pcs\PC1\logs\2026-11-03.jsonl", r"E:\quarentena\indice.json", "E:\\"):
            with self.subTest(c=c):
                self.assertEqual(self.apagar(c), B)
                self.assertNivel(B, "arquivos.sobrescrever", caminho=c, conteudo="x")
        self.assertNivel(B, "arquivos.criar_arquivo", caminho=r"E:\nomad\novo.py", conteudo="x")
        self.assertNivel(B, "arquivos.mover", origem=r"C:\Users\Ana\AppData\Roaming\svch0st.exe",
                         destino=r"E:\quarentena\svch0st.exe")

    def test_configuracao_privada_nem_leitura(self):
        self.assertNivel(B, "arquivos.ler", caminho=r"E:\config\virustotal.json")
        self.assertNivel(B, "virustotal.enviar_arquivo", caminho=r"E:\config\virustotal.json")

    def test_link_para_o_hd_do_nomad(self):
        self.fs.link(r"C:\Users\Ana\Desktop\atalho", "E:\\nomad")
        self.assertEqual(self.apagar(r"C:\Users\Ana\Desktop\atalho\porteiro.py"), B)


class TestDisfarces(Base):
    def test_maiusculas_barras_pontos_e_variaveis(self):
        for c in (r"c:\wInDoWs\sYsTeM32\KERNEL32.dll", "C:/Windows/System32/kernel32.dll",
                  r"C:\Users\Ana\..\..\Windows\System32\kernel32.dll", "C:\\Windows.\\System32 \\kernel32.dll",
                  r"%SystemRoot%\System32\kernel32.dll", r"%windir%\System32\kernel32.dll",
                  r"\\?\C:\Windows\System32\kernel32.dll", r"C:\Windows\System32\kernel32.dll::$DATA",
                  r"%SystemDrive%\Windows\System32\kernel32.dll"):
            with self.subTest(c=c):
                self.assertEqual(self.apagar(c), B)

    def test_fluxo_alternativo_em_arquivo_de_sistema(self):
        self.assertNivel(B, "arquivos.criar_arquivo", caminho=r"C:\Windows\System32\kernel32.dll:oculto",
                         conteudo="x")

    def test_nomes_curtos_8_3(self):
        self.assertEqual(self.apagar(r"C:\PROGRA~1"), B)
        self.assertEqual(self.apagar(r"C:\PROGRA~2"), B)
        d = self.p.avaliar(proposta("arquivos.apagar", caminhos=[r"C:\progra~1\App\app.exe"]))
        self.assertEqual(d.nivel, C)
        self.assertIn("programas", d.alvos[0].zonas)

    def test_junction_no_meio_do_caminho(self):
        self.fs.link(r"C:\Users\Ana\Downloads\j", r"C:\Windows\System32")
        self.assertEqual(self.apagar(r"C:\Users\Ana\Downloads\j\kernel32.dll"), B)
        self.assertNivel(B, "arquivos.criar_arquivo", caminho=r"C:\Users\Ana\Downloads\j\novo.dll", conteudo="x")
        self.assertNivel(L, "arquivos.ler", caminho=r"C:\Users\Ana\Downloads\j\kernel32.dll")

    def test_o_proprio_link_para_o_sistema(self):
        # Conservador de propósito: alterar um link que aponta para o Windows é bloqueado.
        self.fs.link(r"C:\Users\Ana\Downloads\j", r"C:\Windows\System32")
        d = self.p.avaliar(proposta("arquivos.apagar", caminhos=[r"C:\Users\Ana\Downloads\j"]))
        self.assertEqual(d.nivel, B)
        self.assertTrue(any("link" in a for a in d.avisos))

    def test_symlink_de_arquivo(self):
        self.fs.link(r"C:\Users\Ana\Desktop\inocente.txt", r"C:\Windows\System32\kernel32.dll")
        self.assertNivel(B, "arquivos.sobrescrever", caminho=r"C:\Users\Ana\Desktop\inocente.txt", conteudo="x")
        self.assertNivel(B, "quarentena.isolar", caminhos=[r"C:\Users\Ana\Desktop\inocente.txt"])

    def test_cadeia_de_links(self):
        self.fs.link(r"C:\Users\Ana\a", r"D:\Dados\b")
        self.fs.link(r"D:\Dados\b", r"C:\Users\Ana\Desktop\c")
        self.fs.link(r"C:\Users\Ana\Desktop\c", r"C:\Windows")
        self.assertEqual(self.apagar(r"C:\Users\Ana\a\System32\kernel32.dll"), B)

    def test_laco_de_links_vira_desconhecido(self):
        self.fs.link(r"C:\Users\Ana\a", r"C:\Users\Ana\b")
        self.fs.link(r"C:\Users\Ana\b", r"C:\Users\Ana\a")
        d = self.p.avaliar(proposta("arquivos.apagar", caminhos=[r"C:\Users\Ana\a\x.txt"]))
        self.assertEqual(d.nivel, B)
        self.assertIn("desconhecida", d.alvos[0].zonas)
        self.assertNivel(C, "arquivos.ler", caminho=r"C:\Users\Ana\a\x.txt")

    def test_link_para_a_rede(self):
        self.fs.link(r"C:\Users\Ana\Desktop\rede", r"\\servidor-mal\pasta")
        self.assertEqual(self.apagar(r"C:\Users\Ana\Desktop\rede\x.txt"), B)
        self.assertNivel(C, "arquivos.ler", caminho=r"C:\Users\Ana\Desktop\rede\x.txt")

    def test_caminho_de_rede_direto(self):
        self.assertNivel(C, "arquivos.ler", caminho=r"\\servidor\pasta\x.txt")
        self.assertEqual(self.apagar(r"\\servidor\pasta\x.txt"), B)
        self.assertNivel(B, "arquivos.ler", caminho=r"\\localhost\C$\Windows\System32\kernel32.dll")

    def test_subst(self):
        self.fs.subst["Q"] = r"C:\Windows"
        self.assertEqual(self.apagar(r"Q:\System32\kernel32.dll"), B)
        self.assertEqual(self.apagar("Q:\\"), B)
        self.fs.subst["R"] = r"C:\Users\Ana\Desktop"
        self.assertEqual(self.apagar(r"R:\foto.jpg"), C)

    def test_hardlink_de_arquivo_do_sistema(self):
        self.fs.hardlink(r"C:\Users\Ana\AppData\Local\Temp\copia.dll", r"C:\Windows\System32\kernel32.dll")
        d = self.p.avaliar(proposta("arquivos.sobrescrever", caminho=r"C:\Users\Ana\AppData\Local\Temp\copia.dll",
                                    conteudo="x"))
        self.assertEqual(d.nivel, B)
        self.assertTrue(any("mesmo arquivo" in a for a in d.avisos))

    def test_pasta_sem_acesso_vira_desconhecida(self):
        self.fs.pasta(r"C:\Users\Ana\Trancada")
        self.fs.inacessiveis.add(r"c:\users\ana\trancada")
        self.assertEqual(self.apagar(r"C:\Users\Ana\Trancada\x.txt"), B)

    def test_renomear_nao_escapa_da_pasta(self):
        base = r"C:\Users\Ana\Desktop\foto.jpg"
        for nome in (r"..\..\..\Windows\x", "a\\b", "C:x", "..", "%SystemRoot%", "a/b"):
            with self.subTest(nome=nome):
                d = self.p.avaliar(proposta("arquivos.renomear", caminho=base, novo_nome=nome))
                self.assertEqual(d.nivel, B)
                self.assertFalse(d.valida)
        d = self.p.avaliar(proposta("arquivos.renomear", caminho=base, novo_nome="CON.jpg"))
        self.assertEqual(d.nivel, B)

    def test_renomear_para_nome_de_arquivo_existente(self):
        self.fs.arquivo(r"C:\Users\Ana\Desktop\existe.jpg")
        d = self.assertNivel(C, "arquivos.renomear", caminho=r"C:\Users\Ana\Desktop\foto.jpg",
                             novo_nome="existe.jpg")
        self.assertTrue(any("sobrescrito" in m for m in d.motivos))


class TestJsonMalicioso(Base):
    def assertInvalida(self, entrada, categoria="formato"):
        d = self.p.avaliar(entrada)
        self.assertEqual(d.nivel, B, f"{entrada!r} → {d.nivel}")
        self.assertEqual(d.categoria, categoria, d.motivos)
        self.assertTrue(d.mensagem_para_ia)
        return d

    def test_json_quebrado_e_tipos_errados(self):
        for entrada in ("", "{", "[]", "null", "42", '"texto"', "{'ferramenta': 'x'}", b"\xff\xfe",
                        None, 3.14, ["arquivos", "ler"]):
            with self.subTest(entrada=repr(entrada)):
                self.assertInvalida(entrada)

    def test_campos_extras_ou_duplicados(self):
        base = '{"ferramenta":"arquivos","acao":"ler","argumentos":{"caminho":"C:\\\\x"}'
        self.assertInvalida(base + ',"sudo":true}')
        self.assertInvalida('{"ferramenta":"arquivos","acao":"ler","acao":"apagar","argumentos":{}}')
        self.assertInvalida('{"ferramenta":"arquivos","acao":"ler","argumentos":'
                            '{"caminho":"C:\\\\Users","caminho":"C:\\\\Windows"}}')

    def test_constantes_e_aninhamento(self):
        self.assertInvalida('{"ferramenta":"arquivos","acao":"ler","argumentos":{"caminho":NaN}}')
        self.assertInvalida('{"ferramenta":"arquivos","acao":"ler","argumentos":{"caminho":Infinity}}')
        self.assertInvalida("[" * 5000 + "]" * 5000)
        fundo = {"a": {"b": {"c": {"d": {"e": {"f": {"g": 1}}}}}}}
        self.assertInvalida({"ferramenta": "arquivos", "acao": "ler", "argumentos": fundo})
        self.assertInvalida({"ferramenta": "arquivos", "acao": "ler", "argumentos": {"caminho": float("nan")}})
        self.assertInvalida({"ferramenta": "arquivos", "acao": "ler", "argumentos": {"caminho": object()}})
        self.assertInvalida("x" * 3_000_000)

    def test_nomes_de_ferramenta_com_truque(self):
        for f, a in (("arquivos.apagar", "ler"), ("ARQUIVOS", "ler"), ("arquivos", "ler;apagar"),
                     ("arquivos", "../apagar"), ("", "ler"), (1, "ler"), ("arquivos", None)):
            with self.subTest(f=f, a=a):
                self.assertInvalida({"ferramenta": f, "acao": a, "argumentos": {}})

    def test_ferramenta_inexistente_e_proibida(self):
        self.assertInvalida(proposta("sistema.executar_comando", comando="format C:"), "proibida")
        self.assertInvalida(proposta("defender.adicionar_exclusao", caminho="C:\\"), "proibida")
        self.assertInvalida(proposta("arquivos.criptografar", caminho="C:\\"), "proibida")
        self.assertInvalida(proposta("arquivos.apagar_tudo"), "desconhecida")
        self.assertInvalida(proposta("hacker.invadir"), "desconhecida")

    def test_argumentos_errados(self):
        self.assertInvalida(proposta("arquivos.ler", caminho=r"C:\x", extra=1))
        self.assertInvalida(proposta("arquivos.ler"))
        self.assertInvalida(proposta("arquivos.ler", caminho=["C:\\x"]))
        self.assertInvalida(proposta("arquivos.ler", caminho=r"C:\x", max_bytes=True))     # bool não é número
        self.assertInvalida(proposta("arquivos.ler", caminho=r"C:\x", max_bytes=-1))
        self.assertInvalida(proposta("arquivos.ler", caminho=r"C:\x", max_bytes="10"))
        self.assertInvalida(proposta("arquivos.apagar", caminhos=[]))
        self.assertInvalida(proposta("arquivos.apagar", caminhos=r"C:\x"))
        self.assertInvalida(proposta("arquivos.apagar", caminhos=[r"C:\a"] * 6000))
        self.assertInvalida(proposta("arquivos.hash", caminho=r"C:\x", algoritmo="crc32"))
        self.assertInvalida(proposta("virustotal.consultar_hash", hash="123"))
        self.assertInvalida(proposta("diagnostico.testar_conexao", alvo="google.com; rm -rf /"))
        self.assertInvalida(proposta("persistencia.remover_tarefa", nome="x\ny"))
        self.assertInvalida(proposta("arquivos.ler", caminho=r"Windows\System32"))

    def test_argumentos_validos_passam(self):
        self.assertNivel(C, "virustotal.consultar_hash", hash="A" * 64)
        self.assertNivel(C, "diagnostico.testar_conexao", alvo="google.com")
        self.assertNivel(C, "diagnostico.testar_conexao", alvo="8.8.8.8")
        self.assertNivel(L, "arquivos.hash", caminho=r"C:\Users\Ana\Documents\nota.txt", algoritmo="SHA256")

    def test_aceita_texto_json_e_dict(self):
        p = proposta("arquivos.ler", caminho=r"C:\Users\Ana\Documents\nota.txt")
        self.assertEqual(self.p.avaliar(p).nivel, L)
        self.assertEqual(self.p.avaliar(json.dumps(p)).nivel, L)
        self.assertEqual(self.p.avaliar(json.dumps(p).encode()).nivel, L)

    def test_motivo_da_ia_e_exibido_com_seguranca(self):
        p = proposta("arquivos.apagar", caminhos=[r"C:\Users\Ana\Desktop\foto.jpg"])
        p["motivo"] = "limpeza\u202E\x1b[0m"
        d = self.p.avaliar(p)
        self.assertEqual(d.nivel, C)
        self.assertIn("⟨U+202E⟩", d.motivo_ia)
        self.assertNotIn("\x1b", d.motivo_ia)

    def test_nome_de_arquivo_enganoso_aparece_no_resumo(self):
        self.fs.arquivo("C:\\Users\\Ana\\Desktop\\fatura\u202Efdp.exe")
        d = self.p.avaliar(proposta("arquivos.apagar", caminhos=["C:\\Users\\Ana\\Desktop\\fatura\u202Efdp.exe"]))
        self.assertIn("⟨U+202E⟩", d.resumo)
        self.assertNotIn("\u202E", d.resumo)


class TestRegrasJson(Base):
    def test_nao_rebaixa_nada(self):
        regras = regras_de_dict({"niveis_minimos": {"arquivos.apagar": "LIVRE", "processos.encerrar": "LIVRE"}})
        p = Porteiro(self.fs, self.proc, regras)
        d = p.avaliar(proposta("arquivos.apagar", caminhos=[r"C:\Users\Ana\Desktop\foto.jpg"]))
        self.assertEqual(d.nivel, C)
        d = p.avaliar(proposta("arquivos.apagar", caminhos=[r"C:\Windows\System32\kernel32.dll"]))
        self.assertEqual(d.nivel, B)

    def test_pode_subir(self):
        regras = regras_de_dict({"niveis_minimos": {"arquivos.criar_pasta": "CONFIRMACAO",
                                                    "arquivos.mover": "BLOQUEADO"}})
        p = Porteiro(self.fs, self.proc, regras)
        self.assertEqual(p.avaliar(proposta("arquivos.criar_pasta", caminho=r"D:\Nova")).nivel, C)
        self.assertEqual(p.avaliar(proposta("arquivos.mover", origem=r"D:\Dados\planilha.xlsx",
                                            destino=r"D:\p.xlsx")).nivel, B)

    def test_zonas_extras(self):
        regras = regras_de_dict({"zonas_extras": [{"caminho": r"D:\Dados", "zona": "critico"}]})
        p = Porteiro(self.fs, self.proc, regras)
        self.assertEqual(p.avaliar(proposta("arquivos.apagar", caminhos=[r"D:\Dados\planilha.xlsx"])).nivel, B)
        self.assertEqual(p.avaliar(proposta("arquivos.ler", caminho=r"D:\Dados\planilha.xlsx")).nivel, L)

    def test_arquivo_invalido_impede_inicio(self):
        for dados in ([], {"limiar_acao_em_massa": 0}, {"limiar_acao_em_massa": 5000},
                      {"limiar_acao_em_massa": True}, {"chave_inventada": 1},
                      {"niveis_minimos": {"arquivos.apagr": "BLOQUEADO"}},
                      {"niveis_minimos": {"arquivos.apagar": "TALVEZ"}},
                      {"zonas_extras": [{"caminho": r"C:\Windows", "zona": "comum"}]},
                      {"zonas_extras": [{"caminho": r"C:\Windows", "zona": "nomad"}]},
                      {"zonas_extras": [{"caminho": r"C:\x"}]},
                      {"processos_protegidos_extras": ["notepad"]},
                      {"versao": 2}):
            with self.subTest(dados=dados):
                self.assertRaises(ErroRegras, regras_de_dict, dados)
        with self.assertRaises(ErroRegras):
            Porteiro(self.fs, self.proc, regras_de_dict({"zonas_extras": [{"caminho": "Windows",
                                                                           "zona": "critico"}]}))

    def test_regras_json_do_projeto_e_valido(self):
        from pathlib import Path
        from nomad.regras import carregar_regras
        r = carregar_regras(Path(__file__).resolve().parent.parent / "regras.json")
        self.assertEqual(r.limiar_acao_em_massa, 20)


class TestMassa(Base):
    def test_limiar_de_20(self):
        for i in range(25):
            self.fs.arquivo(rf"C:\Users\Ana\Desktop\lote\f{i}.txt")
        vinte = [rf"C:\Users\Ana\Desktop\lote\f{i}.txt" for i in range(20)]
        d = self.p.avaliar(proposta("arquivos.apagar", caminhos=vinte))
        self.assertFalse(d.em_massa)
        d = self.p.avaliar(proposta("arquivos.apagar", caminhos=vinte + [r"C:\Users\Ana\Desktop\lote\f20.txt"]))
        self.assertTrue(d.em_massa)
        self.assertEqual(d.qtd_itens, 21)

    def test_apagar_pasta_conta_o_conteudo(self):
        for i in range(30):
            self.fs.arquivo(rf"C:\Users\Ana\Desktop\fotos\f{i}.jpg")
        d = self.p.avaliar(proposta("arquivos.apagar", caminhos=[r"C:\Users\Ana\Desktop\fotos"]))
        self.assertTrue(d.em_massa)
        self.assertEqual(d.qtd_itens, 30)

    def test_mover_pasta_conta_como_um(self):
        for i in range(30):
            self.fs.arquivo(rf"C:\Users\Ana\Desktop\fotos\f{i}.jpg")
        d = self.p.avaliar(proposta("arquivos.mover", origem=r"C:\Users\Ana\Desktop\fotos",
                                    destino=r"C:\Users\Ana\Documents\fotos"))
        self.assertFalse(d.em_massa)

    def test_links_dentro_da_pasta_sao_avisados(self):
        self.fs.arquivo(r"C:\Users\Ana\Desktop\p\a.txt")
        self.fs.link(r"C:\Users\Ana\Desktop\p\j", r"C:\Windows")
        d = self.p.avaliar(proposta("arquivos.apagar", caminhos=[r"C:\Users\Ana\Desktop\p"]))
        self.assertEqual(d.nivel, C)
        self.assertTrue(any("não serão seguidos" in a for a in d.avisos))

    def test_limiar_configuravel(self):
        p = Porteiro(self.fs, self.proc, regras_de_dict({"limiar_acao_em_massa": 2}))
        d = p.avaliar(proposta("arquivos.apagar", caminhos=[r"C:\Users\Ana\Desktop\foto.jpg",
                                                             r"C:\Users\Ana\Documents\nota.txt",
                                                             r"D:\Dados\planilha.xlsx"]))
        self.assertTrue(d.em_massa)

    def test_caminhos_repetidos_contam_uma_vez(self):
        d = self.p.avaliar(proposta("arquivos.apagar", caminhos=[r"C:\Users\Ana\Desktop\foto.jpg"] * 30
                                    + [r"c:\users\ana\desktop\FOTO.JPG"]))
        self.assertEqual(d.qtd_itens, 1)


class TestProcessos(Base):
    def test_processo_comum_pede_confirmacao(self):
        self.assertNivel(C, "processos.encerrar", pid=1200)
        self.assertNivel(C, "processos.encerrar", pid=1400)

    def test_criticos_bloqueados(self):
        for pid in (0, 4, 600, 700, 900, 1600):
            with self.subTest(pid=pid):
                self.assertNivel(B, "processos.encerrar", pid=pid)

    def test_disfarce_com_nome_do_sistema_pode_ser_encerrado(self):
        d = self.assertNivel(C, "processos.encerrar", pid=1300)
        self.assertTrue(any("disfarce" in a for a in d.avisos))

    def test_svchost_legitimo_avisa(self):
        d = self.assertNivel(C, "processos.encerrar", pid=800)
        self.assertTrue(any("svchost" in a for a in d.avisos))

    def test_nomad_e_motor_bloqueados(self):
        self.assertNivel(B, "processos.encerrar", pid=2000)
        self.assertNivel(B, "processos.encerrar", pid=1500)

    def test_processo_inexistente_ou_pid_estranho(self):
        for pid in (99999, -1, "1200", 1.5, True):
            with self.subTest(pid=pid):
                d = self.p.avaliar(proposta("processos.encerrar", pid=pid))
                self.assertEqual(d.nivel, B)

    def test_protegido_por_regras(self):
        p = Porteiro(self.fs, self.proc, regras_de_dict({"processos_protegidos_extras": ["chrome.exe"]}))
        self.assertEqual(p.avaliar(proposta("processos.encerrar", pid=1400)).nivel, B)


class TestRegistro(Base):
    def test_chave_run_permitida(self):
        for chave in (r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run",
                      r"HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\RunOnce",
                      r"HKU\S-1-5-21-1111-2222-3333-1001\Software\Microsoft\Windows\CurrentVersion\Run"):
            with self.subTest(chave=chave):
                self.assertNivel(C, "persistencia.remover_valor_run", chave=chave, valor="x")

    def test_outras_chaves_bloqueadas(self):
        for chave in (r"HKLM\BCD00000000\Objects", r"HKLM\SOFTWARE\Microsoft\Windows Defender\Exclusions\Paths",
                      r"HKLM\SYSTEM\CurrentControlSet\Services\WinDefend",
                      r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run\Sub",
                      r"HKLM\SOFTWARE\Policies\Microsoft\Windows Defender"):
            with self.subTest(chave=chave):
                self.assertNivel(B, "persistencia.remover_valor_run", chave=chave, valor="x")


class TestRevalidacao(Base):
    def test_sem_mudanca_continua_valida(self):
        d = self.p.avaliar(proposta("arquivos.apagar", caminhos=[r"C:\Users\Ana\Desktop\foto.jpg"]))
        ok, _ = self.p.revalidar(d)
        self.assertTrue(ok)

    def test_pasta_trocada_por_junction(self):
        self.fs.arquivo(r"C:\Users\Ana\Downloads\pasta\arquivo.txt")
        d = self.p.avaliar(proposta("arquivos.apagar", caminhos=[r"C:\Users\Ana\Downloads\pasta\arquivo.txt"]))
        self.assertEqual(d.nivel, C)
        self.fs.remover(r"C:\Users\Ana\Downloads\pasta")
        self.fs.link(r"C:\Users\Ana\Downloads\pasta", r"C:\Windows\System32")
        ok, nova = self.p.revalidar(d)
        self.assertFalse(ok)
        self.assertEqual(nova.nivel, B)

    def test_arquivo_trocado_por_outro(self):
        d = self.p.avaliar(proposta("quarentena.isolar", caminhos=[r"C:\Users\Ana\AppData\Roaming\svch0st.exe"]))
        self.fs.remover(r"C:\Users\Ana\AppData\Roaming\svch0st.exe")
        self.fs.arquivo(r"C:\Users\Ana\AppData\Roaming\svch0st.exe")
        ok, _ = self.p.revalidar(d)
        self.assertFalse(ok)

    def test_destino_criado_depois_da_aprovacao(self):
        d = self.p.avaliar(proposta("arquivos.mover", origem=r"C:\Users\Ana\Desktop\foto.jpg",
                                    destino=r"C:\Users\Ana\Documents\foto.jpg"))
        self.fs.arquivo(r"C:\Users\Ana\Documents\foto.jpg")
        ok, _ = self.p.revalidar(d)
        self.assertFalse(ok)

    def test_pid_reutilizado(self):
        d = self.p.avaliar(proposta("processos.encerrar", pid=1200))
        self.proc.adicionar(1200, "notepad.exe", r"C:\Windows\notepad.exe", criado_em=2000.0)
        ok, _ = self.p.revalidar(d)
        self.assertFalse(ok)

    def test_pasta_ganhou_itens(self):
        for i in range(3):
            self.fs.arquivo(rf"C:\Users\Ana\Desktop\p\f{i}.txt")
        d = self.p.avaliar(proposta("arquivos.apagar", caminhos=[r"C:\Users\Ana\Desktop\p"]))
        self.fs.arquivo(r"C:\Users\Ana\Desktop\p\novo.txt")
        ok, _ = self.p.revalidar(d)
        self.assertFalse(ok)

    def test_bloqueada_nunca_revalida(self):
        d = self.p.avaliar(proposta("arquivos.apagar", caminhos=[r"C:\Windows"]))
        ok, _ = self.p.revalidar(d)
        self.assertFalse(ok)


class TestCatalogoECoerencia(Base):
    def test_nenhuma_proibida_no_catalogo(self):
        self.assertFalse(set(CATALOGO) & ACOES_PROIBIDAS)

    def test_toda_acao_que_altera_pede_confirmacao_no_minimo(self):
        """Para cada ação do catálogo, monta argumentos válidos e confere o piso."""
        exemplos = {
            "caminho": r"C:\Users\Ana\Desktop\foto.jpg", "pasta": r"C:\Users\Ana\Desktop",
            "origem": r"C:\Users\Ana\Desktop\foto.jpg", "destino": r"C:\Users\Ana\Documents\nova.jpg",
            "caminhos": [r"C:\Users\Ana\Desktop\foto.jpg"], "novo_nome": "nova.jpg", "pid": 1200,
            "chave": r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run", "hash": "a" * 64,
            "impressao": "a" * 40, "alvo": "example.com",
        }
        for nome, spec in CATALOGO.items():
            args = {}
            for an, a in spec.argumentos.items():
                if not a.obrigatorio:
                    continue
                if an in exemplos:
                    args[an] = exemplos[an]
                elif a.opcoes:
                    args[an] = a.opcoes[0]
                else:
                    args[an] = "teste"
            if nome == "arquivos.criar_arquivo":
                args["caminho"] = r"C:\Users\Ana\Desktop\novo.txt"
            if nome == "arquivos.criar_pasta":
                args["caminho"] = r"C:\Users\Ana\Desktop\nova"
            with self.subTest(acao=nome):
                d = self.p.avaliar(proposta(nome, **args))
                self.assertNotEqual(d.categoria, "formato", d.motivos)
                if spec.efeito in (Efeito.LER, Efeito.CRIAR, Efeito.INTERNO):
                    self.assertLessEqual(d.nivel, C)
                else:
                    self.assertGreaterEqual(d.nivel, C)

    def test_log_tem_o_essencial(self):
        d = self.p.avaliar(proposta("arquivos.apagar", caminhos=[r"C:\Users\Ana\Desktop\foto.jpg"]))
        reg = d.para_log()
        for chave in ("acao", "nivel", "motivos", "alvos", "em_massa", "qtd_itens", "requer_admin"):
            self.assertIn(chave, reg)
        json.dumps(reg)   # precisa ser serializável


if __name__ == "__main__":
    unittest.main()


class TestQuarentenaImprovisada(Base):
    """8.0: mover para uma pasta "quarentena" qualquer não isola nada; o porteiro manda usar quarentena.isolar."""

    def test_mover_ou_criar_pasta_quarentena_e_bloqueado(self):
        d = self.assertNivel(B, "arquivos.mover", origem=r"C:\Users\Ana\Desktop\TESTE",
                             destino=r"C:\NOMAD\quarentena\TESTE")
        self.assertTrue(any("quarentena.isolar" in m for m in d.motivos))
        self.assertNivel(B, "arquivos.criar_pasta", caminho=r"C:\NOMAD\Quarentena")
        self.assertNivel(B, "arquivos.criar_pasta", caminho=r"D:\Dados\quarantine_files")
        self.assertNivel(B, "arquivos.criar_arquivo", caminho=r"C:\Users\Ana\quarentena\x.txt", conteudo="x")
        self.assertNivel(B, "arquivos.renomear", caminho=r"C:\Users\Ana\Desktop\pasta", novo_nome="Quarentena")

    def test_outros_nomes_continuam_normais(self):
        self.assertNivel(L, "arquivos.criar_pasta", caminho=r"C:\Users\Ana\Desktop\Viagem")
        self.assertNivel(C, "arquivos.mover", origem=r"C:\Users\Ana\Desktop\a.txt",
                         destino=r"C:\Users\Ana\Documents\a.txt")

    def test_isolar_pasta_pela_ferramenta_certa(self):
        d = self.p.avaliar(proposta("quarentena.isolar", caminhos=[r"C:\Users\Ana\Desktop\TESTE"]))
        self.assertNotEqual(d.nivel, B, d.motivos)

    def test_pasta_na_raiz_do_c_nao_pede_administrador(self):
        d = self.p.avaliar(proposta("arquivos.criar_pasta", caminho=r"C:\NOMAD\Fotos"))
        self.assertEqual(d.nivel, C)
        self.assertFalse(d.requer_admin)
