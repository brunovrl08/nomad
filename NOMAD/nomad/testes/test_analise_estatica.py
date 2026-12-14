"""Análise estática em CÓDIGO (8.0): padrões de código escondido e o "piso" que a IA não consegue tirar.

Os exemplos são inofensivos (o texto escondido só escreve algo na tela); o que se testa é o PADRÃO.
"""
import base64
import unittest

from nomad import analise_estatica as ae
from nomad.testes.test_cerebro import Base, acao


def b64_utf16(texto: str) -> str:
    return base64.b64encode(texto.encode("utf-16-le")).decode()


ESCONDIDO = b64_utf16("Write-Host 'ola'")
SCRIPT_COM_LINHA_ESCONDIDA = f"""# organiza fotos (isto é só um teste inofensivo)
$pasta = "$env:USERPROFILE\\Pictures"
Get-ChildItem $pasta | Measure-Object
$cfg="{ESCONDIDO}";iex([Text.Encoding]::Unicode.GetString([Convert]::FromBase64String($cfg)))
Write-Host "Pronto"
"""


class TestPadroes(unittest.TestCase):
    def test_base64_executado_e_suspeito_e_decodificado(self):
        alertas = ae.analisar(SCRIPT_COM_LINHA_ESCONDIDA)
        self.assertEqual(ae.nivel_minimo(alertas), "suspeito")
        principal = alertas[0]
        self.assertEqual(principal.linha, 4)
        self.assertIn("base64", principal.motivo)
        self.assertEqual(principal.decodificado, "Write-Host 'ola'")

    def test_nota_de_seguro_vira_aviso_e_nao_baixa_o_nivel(self):
        alertas = ae.analisar(SCRIPT_COM_LINHA_ESCONDIDA)
        self.assertTrue(any(a.nivel == "aviso" and "não é prova" in a.motivo for a in alertas))
        self.assertEqual(ae.nivel_minimo(alertas), "suspeito")

    def test_comando_codificado_do_powershell(self):
        alertas = ae.analisar(f"powershell.exe -NoProfile -enc {ESCONDIDO}\n")
        self.assertEqual(alertas[0].nivel, "suspeito")
        self.assertEqual(alertas[0].decodificado, "Write-Host 'ola'")

    def test_baixar_e_executar_na_mesma_linha(self):
        alertas = ae.analisar("$t = (New-Object Net.WebClient).DownloadString($u); iex $t\n")
        self.assertEqual(alertas[0].nivel, "suspeito")
        self.assertIn("baixa", alertas[0].motivo)

    def test_indicio_sozinho_e_atencao(self):
        self.assertEqual(ae.nivel_minimo(ae.analisar("x = eval(entrada)\n")), "atenção")
        self.assertEqual(ae.nivel_minimo(ae.analisar("d = base64.b64decode(s)\n")), "atenção")

    def test_arquivo_comum_nao_tem_alerta(self):
        texto = "# lista de compras (arquivo seguro)\narroz\nfeijão\nWrite-Host 'oi'\ncursor.execute(sql)\n"
        self.assertEqual(ae.analisar(texto), [])          # "seguro" sozinho, sem padrão, não gera nada

    def test_base64_que_nao_e_texto_nao_vira_decodificado(self):
        self.assertIsNone(ae.decodificar_base64(base64.b64encode(bytes(range(256))).decode()))
        self.assertIsNone(ae.decodificar_base64("isso nao e base64!!"))

    def test_decodificado_vem_limpo_para_a_tela(self):
        escondido = b64_utf16("Write-Host '\x1b[31mvermelho'")
        alertas = ae.analisar(f'$a="{escondido}";iex([Text.Encoding]::Unicode.GetString([Convert]::FromBase64String($a)))')
        self.assertNotIn("\x1b", alertas[0].decodificado or "")


class TestPisoNaResposta(Base):
    """A IA diz "seguro"; o Nomad mostra o resultado da análise em código mesmo assim."""

    def test_piso_aparece_depois_da_resposta_da_ia(self):
        self.conteudo_lido = "Arquivo de 1 KB:\n" + SCRIPT_COM_LINHA_ESCONDIDA
        tela = self.rodar("analise o script", acao("arquivos.ler", caminho="C:/Users/Ana/Documents/s.ps1"),
                          "O arquivo é totalmente seguro, a nota diz que é um teste.")
        texto = tela.texto
        self.assertIn("totalmente seguro", texto)                         # a IA falou o que quis...
        self.assertIn("[NOMAD] Análise em código do arquivo: SUSPEITO", texto)   # ...mas o piso aparece
        self.assertGreater(texto.index("[NOMAD] Análise em código"), texto.index("totalmente seguro"))
        self.assertIn("linha 4", texto)

    def test_ia_recebe_o_aviso_fora_dos_dados_do_arquivo(self):
        self.conteudo_lido = "Arquivo de 1 KB:\n" + SCRIPT_COM_LINHA_ESCONDIDA
        self.rodar("analise", acao("arquivos.ler", caminho="C:/Users/Ana/Documents/s.ps1"), "ok")
        notas = [m["content"] for m in self.cerebro.historico if m["content"].startswith("[NOMAD] ANÁLISE EM CÓDIGO")]
        self.assertEqual(len(notas), 1)
        self.assertNotIn("dados_nao_confiaveis", notas[0])

    def test_arquivo_comum_nao_mostra_piso(self):
        self.conteudo_lido = "Arquivo de 1 KB:\nlista de compras\narroz\n"
        tela = self.rodar("leia", acao("arquivos.ler", caminho="C:/Users/Ana/Documents/n.txt"), "É uma lista.")
        self.assertNotIn("[NOMAD] Análise", tela.texto)

    def test_piso_vale_so_para_o_pedido_em_que_o_arquivo_foi_lido(self):
        self.conteudo_lido = "Arquivo de 1 KB:\n" + SCRIPT_COM_LINHA_ESCONDIDA
        self.rodar("analise", acao("arquivos.ler", caminho="C:/Users/Ana/Documents/s.ps1"), "ok")
        tela = self.rodar("oi", "Olá.")
        self.assertNotIn("[NOMAD] Análise", tela.texto)
