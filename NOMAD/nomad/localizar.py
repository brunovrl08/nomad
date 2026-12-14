"""
Encontrar pastas e arquivos pelo NOME (versão 8.3).

Problema: o usuário fala "a pasta Projeto Romeo" e a IA pede o caminho completo
ou o id da quarentena, ou inventa um caminho que não existe. Isto é resolvido em
CÓDIGO, não no prompt:

1. Antes de a IA responder, o Nomad procura no texto do usuário nomes depois de
   "pasta" / "arquivo" (ou entre aspas) e, se achar esses nomes nas pastas do
   usuário (Área de Trabalho, Documentos, Downloads...) ou na quarentena, avisa a
   IA com o caminho ou o id certo ([NOMAD], fora do texto do usuário).
2. Se a IA propõe um caminho que não existe, o Nomad procura o último nome do
   caminho nessas pastas; se houver exatamente UM resultado, troca pelo caminho
   real e mostra a troca. O porteiro avalia o caminho já corrigido, como sempre.

Só LÊ nomes de pastas (sem abrir arquivos), sem seguir links, com limite de
itens e de tempo para nunca travar.
"""
from __future__ import annotations

import os
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

PROFUNDIDADE = 4
MAX_ITENS = 40_000
TEMPO_MAXIMO_S = 1.5
MAX_ACHADOS = 8
_PASTAS_DE_BUSCA = ("Área de Trabalho", "Documentos", "Downloads", "Imagens", "Vídeos", "Músicas")
_IGNORAR = frozenset({"node_modules", ".git", "__pycache__", "appdata", "$recycle.bin", "venv", ".venv"})


@dataclass(frozen=True)
class Achado:
    caminho: str
    pasta: bool


def normalizar(nome: str) -> str:
    """Compara nomes sem diferença de maiúsculas, acentos e espaços extras."""
    s = unicodedata.normalize("NFKD", nome or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(s.casefold().replace("_", " ").replace("-", " ").split())


def bases(pastas: dict[str, str]) -> list[str]:
    vistas, saida = set(), []
    for nome in _PASTAS_DE_BUSCA:
        p = pastas.get(nome)
        if p and os.path.isdir(p) and p.casefold() not in vistas:
            vistas.add(p.casefold())
            saida.append(p)
    return saida


def procurar(nome: str, raizes: list[str], profundidade: int = PROFUNDIDADE,
             relogio=time.monotonic) -> list[Achado]:
    """Pastas e arquivos cujo nome é igual a `nome` (sem diferença de maiúsculas/acentos)."""
    alvo = normalizar(nome)
    if len(alvo) < 2:
        return []
    achados: list[Achado] = []
    vistos = 0
    inicio = relogio()
    for raiz in raizes:
        pilha = [(raiz, 0)]
        while pilha:
            atual, nivel = pilha.pop()
            try:
                with os.scandir(atual) as it:
                    entradas = list(it)
            except OSError:
                continue
            for e in entradas:
                vistos += 1
                if vistos > MAX_ITENS or relogio() - inicio > TEMPO_MAXIMO_S:
                    return achados
                try:
                    eh_link = e.is_symlink()
                    eh_pasta = e.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if normalizar(e.name) == alvo:
                    achados.append(Achado(e.path, eh_pasta))
                    if len(achados) >= MAX_ACHADOS:
                        return achados
                if eh_pasta and not eh_link and nivel + 1 < profundidade and e.name.casefold() not in _IGNORAR \
                        and not e.name.startswith("."):
                    pilha.append((e.path, nivel + 1))
    return achados


# --- nomes citados pelo usuário ------------------------------------------------
_ASPAS = re.compile(r"[\"“”'‘’«»]([^\"“”'‘’«»\n]{2,80})[\"“”'‘’«»]")
_DEPOIS_DE = re.compile(r"\b(?:pasta|arquivo|diret[oó]rio|folder|file)\s+(?:chamad[ao]\s+|named\s+|do\s+|da\s+|de\s+)?"
                        r"([^\n,.;:!?\"“”]{2,80})", re.IGNORECASE)
_PALAVRAS_DE_FIM = re.compile(r"\s+(?:que|da|do|de|na|no|em|para|pra|in|on|from|at|e|and|minha|meu|my)\b.*$",
                              re.IGNORECASE)


def nomes_citados(texto: str) -> list[str]:
    """Nomes de pastas/arquivos que o usuário provavelmente citou (do mais longo ao mais curto)."""
    candidatos: list[str] = []
    for m in _ASPAS.finditer(texto or ""):
        candidatos.append(m.group(1).strip())
    for m in _DEPOIS_DE.finditer(texto or ""):
        trecho = m.group(1).strip()
        corte = _PALAVRAS_DE_FIM.sub("", trecho).strip()
        palavras = (corte or trecho).split()
        # "projeto romeo que está..." → tenta "projeto romeo", depois "projeto"
        for n in range(min(len(palavras), 5), 0, -1):
            candidatos.append(" ".join(palavras[:n]))
    vistos, saida = set(), []
    for c in candidatos:
        chave = normalizar(c)
        if len(chave) >= 2 and chave not in vistos and not re.fullmatch(r"[a-z]:?", chave):
            vistos.add(chave)
            saida.append(c)
    return saida[:8]


def pistas_para_ia(texto_usuario: str, pastas: dict[str, str], quarentena=None) -> str | None:
    """Aviso [NOMAD] com os caminhos (e ids da quarentena) dos nomes que o usuário citou."""
    linhas: list[str] = []
    ja = set()
    raizes = bases(pastas)
    isolados = []
    if quarentena is not None:
        try:
            isolados = [i for i in quarentena.itens() if i.get("estado") == "isolado"]
        except Exception:  # noqa: BLE001
            isolados = []
    buscas_no_pc = 0
    for nome in nomes_citados(texto_usuario):
        chave = normalizar(nome)
        # 1) na quarentena (pasta inteira ou arquivo)
        grupos = {}
        for i in isolados:
            if i.get("grupo_pasta") and normalizar(PureWindowsPath(str(i.get("pasta"))).name) == chave:
                grupos[i["grupo_pasta"]] = i.get("pasta")
        for g, p in grupos.items():
            if g not in ja:
                ja.add(g)
                linhas.append(f'- "{nome}" está NA QUARENTENA como pasta: id {g} ({p}). Use esse id em '
                              "quarentena.ler / quarentena.restaurar.")
        for i in isolados:
            if normalizar(PureWindowsPath(str(i.get("origem"))).name.rsplit(".", 1)[0]) == chave \
                    or normalizar(PureWindowsPath(str(i.get("origem"))).name) == chave:
                if i["id"] not in ja:
                    ja.add(i["id"])
                    linhas.append(f'- "{nome}" está NA QUARENTENA como arquivo: id {i["id"]} ({i.get("origem")}).')
        # 2) no PC
        if raizes and not grupos and buscas_no_pc < 3:
            buscas_no_pc += 1
            for a in procurar(nome, raizes):
                if a.caminho.casefold() not in ja:
                    ja.add(a.caminho.casefold())
                    linhas.append(f'- "{nome}" encontrado no PC: {a.caminho} ({"pasta" if a.pasta else "arquivo"}).')
        if len(linhas) >= MAX_ACHADOS:
            break
    if not linhas:
        return None
    return ("NOMES QUE O USUÁRIO CITOU, ENCONTRADOS PELO NOMAD (use estes caminhos e ids; não peça o caminho ao "
            "usuário se houver um só resultado):\n" + "\n".join(linhas))


def corrigir_caminho(caminho: str, pastas: dict[str, str], existe=os.path.exists) -> str | None:
    """Caminho que a IA inventou e não existe → o caminho real, se o NOME existir uma única vez."""
    if not caminho or existe(caminho):
        return None
    nome = PureWindowsPath(caminho.replace("/", "\\")).name.strip()
    if not nome:
        return None
    achados = procurar(nome, bases(pastas))
    return achados[0].caminho if len(achados) == 1 else None
