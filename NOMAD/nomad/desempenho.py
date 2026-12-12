"""
Medição de desempenho de cada PC (desempenho.json), usada pelas estimativas de tempo.

Na primeira execução em cada PC, um teste rápido (poucos segundos) mede:
- leitura do HD do Nomad (influencia o tempo de carregar o modelo);
- leitura do disco do Windows (influencia o tempo das varreduras);
- velocidade de hash do processador (influencia a verificação de integridade).

As leituras de disco usam FILE_FLAG_NO_BUFFERING: o Windows lê direto do
disco, sem usar o cache da memória. Sem isso, um arquivo lido há pouco
pareceria um disco absurdamente rápido. Só são LIDOS arquivos que já existem;
nada é gravado no PC.

A velocidade do modelo de IA (tokens por segundo) entra na Etapa 5, quando o
Nomad passar a conversar com o motor. Até lá o campo fica vazio.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

NOME_ARQUIVO = "desempenho.json"
TAMANHO_MINIMO_TESTE = 32 * 1024 * 1024      # arquivo de teste com pelo menos 32 MB
LIMITE_BYTES = 512 * 1024 * 1024
LIMITE_SEGUNDOS = 1.5
BLOCO = 4 * 1024 * 1024                      # múltiplo do setor, como exige a leitura sem cache
PASTAS_DO_HD = ("modelo", "motor", "python", "ferramentas_externas")


def _ler_sem_cache_windows(caminho: Path, limite_bytes: int, limite_segundos: float) -> tuple[int, float]:
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                              wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k.CreateFileW.restype = wintypes.HANDLE
    k.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                           ctypes.c_void_p]
    k.ReadFile.restype = wintypes.BOOL
    k.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD]
    k.VirtualAlloc.restype = ctypes.c_void_p
    k.VirtualFree.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]

    generic_read, compartilhar_tudo, open_existing = 0x80000000, 0x7, 3
    sem_cache, sequencial = 0x20000000, 0x08000000
    h = k.CreateFileW(str(caminho), generic_read, compartilhar_tudo, None, open_existing, sem_cache | sequencial, None)
    if h is None or h == ctypes.c_void_p(-1).value:
        raise OSError(ctypes.get_last_error(), "não foi possível abrir o arquivo de teste")
    buf = k.VirtualAlloc(None, BLOCO, 0x3000, 0x04)        # memória alinhada à página
    try:
        if not buf:
            raise OSError("sem memória para o teste")
        lidos_total, lidos = 0, wintypes.DWORD()
        inicio = time.perf_counter()
        while lidos_total < limite_bytes and time.perf_counter() - inicio < limite_segundos:
            if not k.ReadFile(h, buf, BLOCO, ctypes.byref(lidos), None) or lidos.value == 0:
                break
            lidos_total += lidos.value
        return lidos_total, time.perf_counter() - inicio
    finally:
        if buf:
            k.VirtualFree(buf, 0, 0x8000)
        k.CloseHandle(h)


def _ler_comum(caminho: Path, limite_bytes: int, limite_segundos: float) -> tuple[int, float]:
    lidos_total = 0
    inicio = time.perf_counter()
    with open(caminho, "rb", buffering=0) as f:
        while lidos_total < limite_bytes and time.perf_counter() - inicio < limite_segundos:
            dados = f.read(BLOCO)
            if not dados:
                break
            lidos_total += len(dados)
    return lidos_total, time.perf_counter() - inicio


def medir_leitura(caminho: Path, limite_bytes: int = LIMITE_BYTES,
                  limite_segundos: float = LIMITE_SEGUNDOS) -> float | None:
    """MB/s lendo o arquivo (sem cache no Windows). None se não deu para medir."""
    try:
        if os.name == "nt":
            lidos, segundos = _ler_sem_cache_windows(caminho, limite_bytes, limite_segundos)
        else:
            lidos, segundos = _ler_comum(caminho, limite_bytes, limite_segundos)
    except OSError:
        return None
    if lidos < 4 * 1024 * 1024 or segundos <= 0:
        return None
    return round(lidos / (1024 * 1024) / segundos, 1)


def _maior_arquivo(pastas: list[Path], tempo_maximo: float = 0.5) -> Path | None:
    """O maior arquivo (>= 32 MB) dentro das pastas, sem seguir links e sem demorar."""
    inicio = time.monotonic()
    melhor, tamanho_melhor = None, TAMANHO_MINIMO_TESTE - 1
    for raiz in pastas:
        pilha = [raiz]
        while pilha and time.monotonic() - inicio < tempo_maximo:
            try:
                with os.scandir(pilha.pop()) as it:
                    for e in it:
                        try:
                            if e.is_symlink() or getattr(e, "is_junction", lambda: False)():
                                continue
                            if e.is_dir(follow_symlinks=False):
                                pilha.append(e.path)
                            elif e.is_file(follow_symlinks=False):
                                t = e.stat(follow_symlinks=False).st_size
                                if t > tamanho_melhor:
                                    melhor, tamanho_melhor = Path(e.path), t
                        except OSError:
                            continue
            except OSError:
                continue
    return melhor


def _pastas_do_sistema() -> list[Path]:
    if os.name != "nt":
        return []
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    if not ctypes.WinDLL("kernel32").GetSystemDirectoryW(buf, 32768):
        return []
    return [Path(buf.value)]


def medir_hash(megabytes: int = 64) -> float:
    dados = os.urandom(1024 * 1024) * megabytes
    inicio = time.perf_counter()
    hashlib.sha256(dados).digest()
    return round(megabytes / max(time.perf_counter() - inicio, 1e-6), 1)


def medir(raiz: Path, pastas_sistema: list[Path] | None = None) -> dict:
    raiz = Path(raiz)
    arq_hd = _maior_arquivo([raiz / p for p in PASTAS_DO_HD if (raiz / p).is_dir()])
    arq_sis = _maior_arquivo(_pastas_do_sistema() if pastas_sistema is None else pastas_sistema)
    return {
        "versao_formato": 1,
        "medido_em": datetime.now().astimezone().isoformat(timespec="seconds"),
        "leitura_hd_nomad_mb_s": medir_leitura(arq_hd) if arq_hd else None,
        "leitura_disco_sistema_mb_s": medir_leitura(arq_sis) if arq_sis else None,
        "hash_mb_s": medir_hash(),
        "tokens_por_segundo": {},       # preenchido na Etapa 5, por modelo
        "observacao": None if arq_hd else "ainda não há arquivo grande no HD para medir a leitura (ex.: um modelo)",
    }


def carregar(pasta_pc: Path) -> dict | None:
    p = Path(pasta_pc) / NOME_ARQUIVO
    try:
        if p.is_symlink() or p.stat().st_size > 256 * 1024:
            return None
        dados = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(dados, dict) or dados.get("versao_formato") != 1:
        return None
    return dados


def salvar(pasta_pc: Path, dados: dict) -> None:
    p = Path(pasta_pc) / NOME_ARQUIVO
    if p.is_symlink():
        raise OSError("desempenho.json foi trocado por um link")
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def garantir(raiz: Path, pasta_pc: Path, mostrar: Callable[[str], None]) -> dict:
    """Mede na primeira vez (ou se a medição anterior não tinha o HD) e reaproveita depois."""
    atual = carregar(pasta_pc)
    if atual is not None and atual.get("leitura_hd_nomad_mb_s") is not None:
        return atual
    if atual is not None and _maior_arquivo([Path(raiz) / p for p in PASTAS_DO_HD if (Path(raiz) / p).is_dir()]) is None:
        return atual        # continua sem arquivo grande para medir; não adianta repetir
    mostrar("Medindo o desempenho deste PC (poucos segundos)...")
    novo = medir(raiz)
    if atual is not None:
        novo["tokens_por_segundo"] = atual.get("tokens_por_segundo") or {}
    try:
        salvar(pasta_pc, novo)
    except OSError as e:
        mostrar(f"Aviso: não foi possível gravar o desempenho.json ({e})")
    return novo
