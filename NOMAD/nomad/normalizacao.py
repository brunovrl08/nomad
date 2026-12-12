"""
Normalização TEXTUAL de caminhos e chaves de registro, mais exibição segura.

Esta é a primeira metade da normalização: tudo que dá para fazer só olhando o
texto, sem tocar no disco. A segunda metade (nomes 8.3, links, junctions,
subst, hardlinks, volumes) está em sistema_windows.py.

Princípios:
- Recusar em vez de adivinhar. Caminho relativo, curinga, variável
  desconhecida ou sintaxe estranha → CaminhoInvalido (o LLM refaz).
- Acesso direto a dispositivo ou a objetos internos do Windows → CaminhoProibido.
- As variáveis de ambiente aceitas vêm de um mapa CONFIÁVEL montado pelo
  Nomad a partir das APIs do Windows, nunca do ambiente do processo (que um
  malware pode envenenar, por exemplo fazendo TEMP=C:\\Windows).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping

TAMANHO_MAXIMO_CAMINHO = 32767


class CaminhoInvalido(ValueError):
    """Caminho malformado ou ambíguo. O LLM deve corrigir e propor de novo."""


class CaminhoProibido(ValueError):
    """Caminho que o Nomad nunca deve tocar (dispositivos, objetos internos)."""


# Nomes de dispositivo do Windows. "nul.txt" ou "CON .log" também caem aqui.
NOMES_RESERVADOS = frozenset(
    {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$", "CLOCK$"}
    | {f"COM{c}" for c in "0123456789¹²³"}
    | {f"LPT{c}" for c in "0123456789¹²³"}
)
CARACTERES_PROIBIDOS_NOME = frozenset('<>"|?*')
SERVIDORES_LOCAIS = frozenset({"localhost", ".", "?", "127.0.0.1", "::1", "0.0.0.0", "[::1]"})

_UNIDADE_ABSOLUTA = re.compile(r"^[A-Za-z]:\\")
_VARIAVEL = re.compile(r"%([A-Za-z0-9_()]+)%")


@dataclass(frozen=True)
class CaminhoTextual:
    """Caminho normalizado só pelo texto."""

    raiz: str                       # "C:\\" ou "\\\\servidor\\pasta\\"
    componentes: tuple[str, ...]    # partes depois da raiz, já limpas
    unc: bool = False               # caminho de rede
    fluxo: str | None = None        # fluxo alternativo NTFS (arquivo.txt:fluxo)

    @property
    def exibicao(self) -> str:
        return self.raiz + "\\".join(self.componentes)

    @property
    def chave(self) -> str:
        """Forma usada para comparar (o Windows não diferencia maiúsculas)."""
        return self.exibicao.casefold()

    @property
    def pai(self) -> "CaminhoTextual":
        if not self.componentes:
            raise CaminhoInvalido("a raiz da unidade não tem pasta-mãe")
        return CaminhoTextual(self.raiz, self.componentes[:-1], self.unc)


def _checar_texto_basico(s: str, contexto: str, max_tamanho: int) -> None:
    if not s:
        raise CaminhoInvalido(f"{contexto} vazio")
    if len(s) > max_tamanho:
        raise CaminhoInvalido(f"{contexto} longo demais ({len(s)} caracteres)")
    for c in s:
        o = ord(c)
        if o < 32 or 0x7F <= o <= 0x9F:
            raise CaminhoInvalido(f"{contexto} contém caracteres de controle")
    try:
        s.encode("utf-16-le")
    except UnicodeEncodeError:
        raise CaminhoInvalido(f"{contexto} contém texto Unicode inválido") from None


def _expandir_variaveis(s: str, variaveis: Mapping[str, str]) -> str:
    """Expande %VAR% usando SÓ o mapa confiável. Uma única passada, sem recursão."""

    def troca(m: re.Match) -> str:
        nome = m.group(1).upper()
        if nome not in variaveis:
            raise CaminhoInvalido(f"variável de ambiente não permitida: %{m.group(1)}%")
        return variaveis[nome]

    return _VARIAVEL.sub(troca, s)


def _eh_reservado(nome: str) -> bool:
    base = nome.split(".")[0].rstrip(" ").upper()
    return base in NOMES_RESERVADOS


def _separar_fluxo(componente: str) -> tuple[str, str | None]:
    """Trata 'arquivo:fluxo:tipo'. Devolve (nome, fluxo ou None)."""
    nome, _, resto = componente.partition(":")
    fluxo, _, tipo = resto.partition(":")
    tipo_m = tipo.upper()
    if ":" in tipo:
        raise CaminhoInvalido("sintaxe de fluxo NTFS inválida")
    # 'arquivo::$DATA' e 'pasta::$INDEX_ALLOCATION' são o PRÓPRIO arquivo/pasta.
    if fluxo == "" and tipo_m in ("$DATA", "$INDEX_ALLOCATION"):
        return nome, None
    if fluxo.upper() == "$I30" and tipo_m == "$INDEX_ALLOCATION":
        return nome, None
    if fluxo and tipo_m in ("", "$DATA"):
        if any(c in CARACTERES_PROIBIDOS_NOME or c in "\\/" for c in fluxo):
            raise CaminhoInvalido("nome de fluxo NTFS inválido")
        return nome, fluxo
    raise CaminhoInvalido("fluxo NTFS não suportado")


def _limpar_componentes(partes: list[str]) -> tuple[list[str], str | None]:
    """Aplica as regras do Win32 a cada parte do caminho."""
    nao_vazias = [p for p in partes if p != ""]  # barras repetidas viram uma só
    saida: list[str] = []
    fluxo: str | None = None
    for i, parte in enumerate(nao_vazias):
        ultima = i == len(nao_vazias) - 1
        if parte == ".":
            continue
        if parte == "..":
            if saida:
                saida.pop()       # nunca sobe acima da raiz (igual ao Windows)
            continue
        if ":" in parte:
            if not ultima:
                raise CaminhoInvalido("':' só pode aparecer depois da letra da unidade")
            parte, fluxo = _separar_fluxo(parte)
        # O Win32 ignora pontos e espaços no fim de cada nome: 'Windows.' = 'Windows'.
        limpo = parte.rstrip(" .")
        if not limpo:
            raise CaminhoInvalido(f"nome formado só por pontos/espaços: {parte!r}")
        if any(c in CARACTERES_PROIBIDOS_NOME for c in limpo):
            raise CaminhoInvalido('curingas e caracteres proibidos (< > " | ? *) não são aceitos')
        if _eh_reservado(limpo):
            raise CaminhoProibido(f"nome de dispositivo do Windows: {limpo}")
        saida.append(limpo)
    return saida, fluxo


def normalizar_caminho(bruto: object, variaveis: Mapping[str, str]) -> CaminhoTextual:
    """Normaliza um caminho vindo do LLM (texto não confiável)."""
    if not isinstance(bruto, str):
        raise CaminhoInvalido("o caminho precisa ser texto")
    s = bruto.strip()
    _checar_texto_basico(s, "caminho", TAMANHO_MAXIMO_CAMINHO)
    s = _expandir_variaveis(s, variaveis)
    s = s.replace("/", "\\")
    m = s.upper()

    # --- prefixos especiais ------------------------------------------------
    if m.startswith("\\\\?\\UNC\\"):
        s = "\\\\" + s[8:]
    elif m.startswith("\\\\?\\") or m.startswith("\\??\\"):
        resto = s[4:]
        if re.match(r"^[A-Za-z]:(\\|$)", resto):
            s = resto
        elif resto.upper().startswith("VOLUME{"):
            raise CaminhoInvalido("use a letra da unidade (ex.: C:\\...) em vez de \\\\?\\Volume{...}")
        else:
            raise CaminhoProibido("acesso a objeto interno do Windows (\\\\?\\...)")
    elif m.startswith("\\\\.\\"):
        raise CaminhoProibido("acesso direto a dispositivo (\\\\.\\...)")
    elif m.startswith("\\DEVICE\\") or m.startswith("\\GLOBAL??\\") or m.startswith("\\GLOBALROOT"):
        raise CaminhoProibido("acesso a objeto interno do Windows")

    # --- caminho de rede (UNC) ---------------------------------------------
    if s.startswith("\\\\"):
        partes = s[2:].split("\\")
        servidor = partes[0] if partes else ""
        compartilhamento = partes[1] if len(partes) > 1 else ""
        if not servidor or not compartilhamento:
            raise CaminhoInvalido("caminho de rede incompleto (use \\\\servidor\\pasta\\...)")
        if servidor.casefold() in SERVIDORES_LOCAIS or servidor.startswith("127."):
            raise CaminhoProibido("caminho de rede apontando para o próprio PC")
        if compartilhamento.endswith("$"):
            raise CaminhoProibido("compartilhamento administrativo (ex.: C$, ADMIN$)")
        if any(c in CARACTERES_PROIBIDOS_NOME or c == ":" for c in servidor + compartilhamento):
            raise CaminhoInvalido("nome de servidor ou compartilhamento inválido")
        comps, fluxo = _limpar_componentes(partes[2:])
        return CaminhoTextual(f"\\\\{servidor}\\{compartilhamento}\\", tuple(comps), True, fluxo)

    # --- caminho local ------------------------------------------------------
    if not _UNIDADE_ABSOLUTA.match(s):
        raise CaminhoInvalido(
            "o caminho precisa ser absoluto e começar com a letra da unidade (ex.: C:\\Users\\...)")
    comps, fluxo = _limpar_componentes(s[3:].split("\\"))
    return CaminhoTextual(s[0].upper() + ":\\", tuple(comps), False, fluxo)


# ---------------------------------------------------------------------------
# Registro
# ---------------------------------------------------------------------------
_COLMEIAS = {
    "HKLM": "HKLM", "HKEY_LOCAL_MACHINE": "HKLM",
    "HKCU": "HKCU", "HKEY_CURRENT_USER": "HKCU",
    "HKU": "HKU", "HKEY_USERS": "HKU",
    "HKCR": "HKCR", "HKEY_CLASSES_ROOT": "HKCR",
    "HKCC": "HKCC", "HKEY_CURRENT_CONFIG": "HKCC",
}


def normalizar_chave_registro(bruto: object) -> str:
    """Normaliza uma chave de registro para a forma 'HKLM\\SOFTWARE\\...' em MAIÚSCULAS."""
    if not isinstance(bruto, str):
        raise CaminhoInvalido("a chave de registro precisa ser texto")
    s = bruto.strip()
    _checar_texto_basico(s, "chave de registro", 512)
    s = s.replace("/", "\\")
    for prefixo in ("MICROSOFT.POWERSHELL.CORE\\REGISTRY::", "REGISTRY::"):
        if s.upper().startswith(prefixo):
            s = s[len(prefixo):]
    if s.upper().startswith("\\REGISTRY\\MACHINE"):
        s = "HKLM" + s[len("\\REGISTRY\\MACHINE"):]
    elif s.upper().startswith("\\REGISTRY\\USER"):
        s = "HKU" + s[len("\\REGISTRY\\USER"):]
    partes = [p for p in s.split("\\") if p != ""]
    if not partes:
        raise CaminhoInvalido("chave de registro vazia")
    colmeia = partes[0].rstrip(":").upper()   # aceita 'HKLM:' do PowerShell
    if colmeia not in _COLMEIAS:
        raise CaminhoInvalido(f"colmeia de registro desconhecida: {partes[0]}")
    for p in partes[1:]:
        if p.strip(" .") == "" or p in (".", ".."):
            raise CaminhoInvalido("parte vazia ou '..' em chave de registro")
    return "\\".join([_COLMEIAS[colmeia]] + partes[1:]).upper()


# ---------------------------------------------------------------------------
# Exibição segura
# ---------------------------------------------------------------------------
# Caracteres que alteram a ordem ou a aparência do texto (ex.: o truque
# 'fdp.exe' que aparece como 'exe.pdf' com U+202E). Nomes de arquivos
# maliciosos podem conter isso; na tela de confirmação eles ficam VISÍVEIS.
_INVISIVEIS = (
    set(range(0x202A, 0x202F)) | set(range(0x2066, 0x206A))
    | {0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x061C, 0xFEFF, 0x00AD}
)


def texto_seguro(s: object, max_tamanho: int = 300) -> str:
    """Prepara um texto não confiável para aparecer na tela ou no log."""
    s = str(s)
    saida = []
    for c in s:
        o = ord(c)
        if o < 32 or 0x7F <= o <= 0x9F or o in _INVISIVEIS or 0xD800 <= o <= 0xDFFF:
            saida.append(f"⟨U+{o:04X}⟩")
        else:
            saida.append(c)
    r = "".join(saida)
    if len(r) > max_tamanho:
        r = r[: max_tamanho - 1] + "…"
    return r
