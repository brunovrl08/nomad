"""
Detector de ransomware (somente leitura: nada é aberto com programa, executado ou alterado).

Procura, nas pastas pessoais do usuário (Área de Trabalho, Documentos,
Imagens, Vídeos, Músicas, Downloads):
- RAJADA: muitos arquivos modificados em poucos minutos;
- EXTENSÕES EM MASSA: muitos arquivos recentes com uma extensão desconhecida
  ou típica de ransomware (foto.jpg.locked, relatorio.docx.wxyz);
- CONTEÚDO EMBARALHADO: arquivos .jpg/.pdf/.docx... recentes cujo começo não
  bate com o tipo (o ransomware cifra o conteúdo e mantém o nome);
- BILHETES DE RESGATE: arquivos como LEIA_PARA_RECUPERAR.txt, _readme.txt,
  HOW_TO_DECRYPT.html em várias pastas.
E, nos processos: comandos que apagam as cópias de segurança do Windows
(vssadmin delete shadows...) e programas gravando muito no disco agora.

Limites para não travar: tempo máximo e número máximo de arquivos por
verificação (o resultado diz quando a varredura ficou incompleta).
"""
from __future__ import annotations

import os
import re
import stat
import time
from collections import Counter
from dataclasses import dataclass, field

from ..normalizacao import texto_seguro
from .coleta import Coletor
from .processos import linha_resumida
from .sinais import sinais_do_processo

HORAS_PADRAO = 24
TEMPO_MAXIMO = 15.0                # segundos de varredura
MAX_ENTRADAS = 400_000
JANELA_S = 10 * 60                 # rajada: arquivos modificados dentro de 10 minutos
RAJADA_MINIMA = 300
EXTENSAO_EM_MASSA = 50
MAX_AMOSTRA_CONTEUDO = 200

EXTENSOES_RANSOMWARE = frozenset({
    "locked", "encrypted", "crypt", "crypted", "crypto", "enc", "wncry", "wncryt", "wcry", "locky", "zepto",
    "cerber", "cerber3", "odin", "thor", "aesir", "lockbit", "ryk", "ryuk", "conti", "phobos", "dharma", "wallet",
    "arena", "makop", "stop", "djvu", "akira", "royal", "blackcat", "babuk", "hive", "basta", "medusa", "rhysida",
    "pay2key", "nemty", "sodinokibi", "revil", "maze", "egregor", "clop", "cl0p", "globeimposter", "gandcrab",
    "krab", "crab", "petya", "badrabbit", "teslacrypt", "vvv", "ccc", "ecc", "exx", "xyz", "zzz", "aaa", "abc",
    "micro", "ttt", "r5a", "kraken", "darkness", "nochance", "hydracrypt", "kkk", "btc", "fun", "gws", "btcware",
})
# Extensões comuns (não acusar "desconhecida" por elas).
EXTENSOES_COMUNS = frozenset("""
txt md log csv tsv json xml yml yaml ini cfg conf toml html htm css js mjs ts tsx jsx py pyw pyc java class jar
c h cpp hpp cs vb go rs rb php pl sh bat cmd ps1 psm1 vbs sql db sqlite sqlite3 mdb accdb
doc docx docm dot dotx xls xlsx xlsm xlsb xlt xltx ppt pptx pptm pps ppsx odt ods odp rtf pdf epub mobi azw3 xps oxps
one onetoc2 pub vsd vsdx msg eml pst ost ics vcf
jpg jpeg jfif png gif bmp tif tiff webp heic heif ico svg psd psb ai eps raw cr2 cr3 nef arw dng orf rw2 xcf kra
mp3 wav flac aac ogg oga opus m4a wma aiff mid midi amr
mp4 mkv avi mov wmv flv webm m4v mpg mpeg 3gp ts vob srt ass sub
zip rar 7z tar gz tgz bz2 xz zst cab iso img vhd vhdx dmg
exe msi msix appx dll sys drv ocx cpl scr lnk url ini inf reg cat
ttf otf woff woff2 fon fnt
torrent part crdownload tmp temp bak old swp lock cache dat bin pak sav dmp
blend obj fbx stl 3mf gltf glb dwg dxf skp step stp iges
ipynb rmd r m mat sav dta sas spss
gpx kml kmz geojson
nomad nomad_q gguf safetensors ckpt pt pth onnx
""".split())
_BILHETE = re.compile(
    r"(decrypt|decryption|descriptograf|recover[ _-]?(my|your)?[ _-]?files|restore[ _-]?(my|your)?[ _-]?files|"
    r"recuperar[ _-]?(seus|os)?[ _-]?arquivos|how[ _-]?to[ _-]?(back|restore|recover|decrypt|get)|ransom|resgate|^_readme\.txt$|"
    r"read[ _-]?me[ _-]?(now|!|to[ _-]?decrypt|for[ _-]?decrypt)|^!+.*read.*!+|your[ _-]?files|seus[ _-]?arquivos|"
    r"files[ _-]?encrypted|help[ _-]?decrypt|unlock[ _-]?files|leia[ _-]?(me|isto))", re.IGNORECASE)
_EXT_BILHETE = (".txt", ".html", ".htm", ".hta", ".url", ".rtf")
# Começo esperado de cada tipo (magic bytes).
_ASSINATURAS_TIPO: dict[str, tuple[bytes, ...]] = {
    ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",), ".png": (b"\x89PNG\r\n\x1a\n",),
    ".gif": (b"GIF87a", b"GIF89a"), ".pdf": (b"%PDF",), ".bmp": (b"BM",),
    ".docx": (b"PK\x03\x04",), ".xlsx": (b"PK\x03\x04",), ".pptx": (b"PK\x03\x04",), ".zip": (b"PK\x03\x04", b"PK\x05\x06"),
    ".odt": (b"PK\x03\x04",), ".ods": (b"PK\x03\x04",),
    ".doc": (b"\xd0\xcf\x11\xe0",), ".xls": (b"\xd0\xcf\x11\xe0",), ".ppt": (b"\xd0\xcf\x11\xe0",),
    ".rar": (b"Rar!",), ".7z": (b"7z\xbc\xaf\x27\x1c",), ".mp3": (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"),
}


@dataclass
class Varredura:
    arquivos: int = 0
    pastas: int = 0
    completa: bool = True
    recentes: list[tuple[str, float, int]] = field(default_factory=list)     # (caminho, mtime, tamanho)
    bilhetes: list[str] = field(default_factory=list)


def _extensoes(nome: str) -> tuple[str, str]:
    """(última extensão, penúltima) em minúsculas, sem ponto."""
    partes = nome.casefold().split(".")
    if len(partes) < 2:
        return "", ""
    return partes[-1], (partes[-2] if len(partes) >= 3 else "")


def varrer(pastas: list[str], desde: float, tempo_maximo: float = TEMPO_MAXIMO,
           max_entradas: int = MAX_ENTRADAS) -> Varredura:
    v = Varredura()
    limite = time.monotonic() + tempo_maximo
    pilha = [p for p in pastas if p and os.path.isdir(p)]
    vistas: set[str] = set()
    entradas = 0
    while pilha:
        pasta = pilha.pop()
        chave = os.path.normcase(os.path.abspath(pasta))
        if chave in vistas:
            continue
        vistas.add(chave)
        v.pastas += 1
        try:
            with os.scandir(pasta) as it:
                for e in it:
                    entradas += 1
                    if entradas > max_entradas or time.monotonic() > limite:
                        v.completa = False
                        return v
                    try:
                        if e.is_symlink():
                            continue                         # links e junctions não são seguidos
                        if e.is_dir(follow_symlinks=False):
                            st = e.stat(follow_symlinks=False)
                            if getattr(st, "st_file_attributes", 0) & 0x400:   # ponto de nova análise
                                continue
                            pilha.append(e.path)
                            continue
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if not stat.S_ISREG(st.st_mode):
                        continue
                    v.arquivos += 1
                    nome = e.name
                    if nome.casefold().endswith(_EXT_BILHETE) and _BILHETE.search(nome):
                        v.bilhetes.append(e.path)
                    if st.st_mtime >= desde:
                        v.recentes.append((e.path, st.st_mtime, st.st_size))
        except OSError:
            continue
    return v


def _conteudo_nao_bate(caminho: str) -> bool | None:
    ext = os.path.splitext(caminho)[1].casefold()
    esperado = _ASSINATURAS_TIPO.get(ext)
    if not esperado:
        return None
    try:
        with open(caminho, "rb") as f:                       # só lê os primeiros bytes; nada é executado
            inicio = f.read(16)
    except OSError:
        return None
    if not inicio:
        return None
    return not inicio.startswith(esperado)


def analisar(v: Varredura) -> list[tuple[bool, str]]:
    """Lista de (forte, texto) com o que foi encontrado nos arquivos."""
    achados: list[tuple[bool, str]] = []
    recentes = v.recentes
    # Rajada: a janela de 10 minutos com mais modificações.
    if recentes:
        tempos = sorted(m for _, m, _ in recentes)
        maior, inicio_maior, j = 0, tempos[0], 0
        for i, t in enumerate(tempos):
            while t - tempos[j] > JANELA_S:
                j += 1
            if i - j + 1 > maior:
                maior, inicio_maior = i - j + 1, tempos[j]
        if maior >= RAJADA_MINIMA:
            quando = time.strftime("%d/%m %H:%M", time.localtime(inicio_maior))
            achados.append((False, f"rajada de modificações: {maior} arquivos alterados em 10 minutos "
                                   f"(a partir de {quando})"))
    # Extensões.
    contagem: Counter[str] = Counter()
    dupla: Counter[str] = Counter()
    for caminho, _, _ in recentes:
        ult, pen = _extensoes(os.path.basename(caminho))
        if not ult:
            continue
        contagem[ult] += 1
        if pen in EXTENSOES_COMUNS and ult not in EXTENSOES_COMUNS:
            dupla[ult] += 1
    for ext, n in contagem.most_common():
        if ext in EXTENSOES_RANSOMWARE and n >= 5:
            achados.append((True, f"{n} arquivos recentes com a extensão .{texto_seguro(ext, 30)}, "
                                  f"usada por ransomware conhecido"))
        elif ext not in EXTENSOES_COMUNS and n >= EXTENSAO_EM_MASSA and n >= 0.3 * len(recentes):
            forte = dupla.get(ext, 0) >= EXTENSAO_EM_MASSA // 2
            achados.append((forte, f"{n} arquivos recentes com a extensão desconhecida .{texto_seguro(ext, 30)}"
                                   + (" colada depois da extensão original (ex.: foto.jpg."
                                      f"{texto_seguro(ext, 30)})" if forte else "")))
    # Conteúdo que não bate com o tipo.
    candidatos = [c for c, _, tam in sorted(recentes, key=lambda x: -x[1])
                  if tam > 0 and os.path.splitext(c)[1].casefold() in _ASSINATURAS_TIPO][:MAX_AMOSTRA_CONTEUDO]
    testados = errados = 0
    for c in candidatos:
        r = _conteudo_nao_bate(c)
        if r is None:
            continue
        testados += 1
        errados += r
    if testados >= 10 and errados >= 10 and errados >= 0.5 * testados:
        achados.append((True, f"{errados} de {testados} arquivos recentes (fotos, PDFs, documentos) com o "
                              "conteúdo embaralhado: o começo do arquivo não bate com o tipo"))
    # Bilhetes de resgate.
    if v.bilhetes:
        pastas = {os.path.dirname(b) for b in v.bilhetes}
        exemplos = ", ".join(texto_seguro(os.path.basename(b), 60) for b in v.bilhetes[:3])
        achados.append((len(pastas) >= 2, f"{len(v.bilhetes)} arquivo(s) com cara de bilhete de resgate em "
                                          f"{len(pastas)} pasta(s) (ex.: {exemplos})"))
    return achados


def verificar(coletor: Coletor | None, pastas: dict[str, str], horas: int | None = None) -> str:
    horas = max(1, min(int(horas or HORAS_PADRAO), 72))
    desde = time.time() - horas * 3600
    lista = [c for c in pastas.values() if c]
    v = varrer(lista, desde)
    achados = analisar(v)

    processos_achados: list[str] = []
    gravando: list[str] = []
    avisos: list[str] = []
    if coletor is not None:
        a = coletor.amostrar(2.0, assinaturas=True, gpu=False)
        avisos = a.avisos
        for p in a.processos:
            sinais = sinais_do_processo(p, a, coletor.pasta_windows)
            if any(s.codigo == "apaga_copias_de_seguranca" for s in sinais):
                processos_achados.append(linha_resumida(p, "[SUSPEITO]") + "\n    - " +
                                         "; ".join(s.texto for s in sinais))
        top = sorted((p for p in a.processos if (p.escrita_bps or 0) >= 5 * 1024 * 1024),
                     key=lambda p: -(p.escrita_bps or 0))[:3]
        gravando = [f"{texto_seguro(p.nome, 60)} (PID {p.pid}): {p.escrita_bps / (1024 * 1024):.0f} MB/s"
                    for p in top]

    fortes = [t for f, t in achados if f] + (["comando apagando as cópias de segurança do Windows"]
                                              if processos_achados else [])
    onde = "pastas pessoais" if "Pasta escolhida" not in pastas else f"pastas de {texto_seguro(lista[0], 200)}"
    linhas = [f"Verificação de ransomware: {v.arquivos} arquivos em {v.pastas} {onde}; "
              f"{len(v.recentes)} modificados nas últimas {horas} h."]
    if not v.completa:
        linhas.append("Aviso: a varredura parou no limite de tempo/arquivos; o resultado é PARCIAL.")
    if fortes:
        linhas.append("SINAIS FORTES DE RANSOMWARE:")
    elif achados:
        linhas.append("Sinais que merecem atenção (podem ter explicação normal, como copiar ou baixar muitos arquivos):")
    else:
        linhas.append("Nenhum sinal de ransomware encontrado.")
    for forte, texto in achados:
        linhas.append(f"  - {'[forte] ' if forte else ''}{texto}")
    if processos_achados:
        linhas.append("  - [forte] processos tentando apagar as cópias de segurança:")
        linhas.extend("    " + l for l in "\n".join(processos_achados).split("\n"))
    if gravando and (fortes or achados):
        linhas.append("Programas gravando mais no disco agora: " + "; ".join(gravando))
    for aviso in avisos:
        linhas.append(f"Aviso: {aviso}")
    return "\n".join(linhas)
