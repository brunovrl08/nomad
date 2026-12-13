"""
Cores do aplicativo (versão 8.0), tiradas da logo do Nomad (o "Porteiro N").

Um lugar só para as cores: a janela do aplicativo (app.py) usa daqui. Verde,
amarelo e vermelho continuam com o mesmo sentido de sempre (protegido,
suspeito, ameaça) e não são usados como cor da marca.
"""
AZUL = "#5B8CFF"           # cor principal (botões, aba ativa, edição Nomad)
VIOLETA = "#8B5CF6"        # segunda cor da logo
AZUL_CLARO = "#C7D7FF"
AZUL_ESCURO = "#1E2140"    # fundo da aba ativa
TEXTO_SOBRE_AZUL = "#0B1020"

FUNDO = "#0f1115"
LATERAL = "#14171d"
CARTAO = "#171b22"
BORDA = "#242a35"
BORDA_FRACA = "#222731"
BOTAO = "#1b2029"
BOTAO_BORDA = "#2c3340"
FUNDO_ENTRADA = "#0f1115"     # campos de texto e linhas dentro de cartões (sempre sólido)

TEXTO = "#e3e6ea"
TEXTO_FRACO = "#9aa2ad"
TEXTO_APAGADO = "#7f8794"

VERDE = "#6fcf7f"
VERDE_CLARO = "#bff0c9"
VERDE_FUNDO = "#12201a"
VERDE_BORDA = "#23432f"
AMARELO = "#f2c94c"
VERMELHO = "#ff7b7b"
VERMELHO_FUNDO = "#241517"
VERMELHO_BORDA = "#5a2a2f"

# cor de cada edição (o mesmo nome usado em edicoes.py)
COR_EDICAO = {"azul": AZUL, "verde": VERDE, "vermelho": VERMELHO, "ciano": "#56c8d8", "magenta": "#d48be0"}


def usar_fundo_translucido() -> None:
    """Modo translúcido (aparencia.py): o fundo da janela fica preto puro, que o Windows 11 mostra
    como vidro; cartões e botões continuam sólidos para o texto ficar legível."""
    global FUNDO, LATERAL
    FUNDO = "#000000"
    LATERAL = "#000000"
