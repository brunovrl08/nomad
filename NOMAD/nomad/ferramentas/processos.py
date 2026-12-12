"""
Ferramenta "processos": listar, ver detalhes e encerrar.

listar e detalhes só leem (psutil + PowerShell, ver coleta.py). encerrar só
roda DEPOIS do porteiro: ele já bloqueou processos essenciais do Windows, o
Defender e o próprio Nomad, pediu a confirmação do usuário e, logo antes de
executar, conferiu que o PID ainda é o MESMO processo (mesmo horário de
criação e mesmo executável), para não encerrar outro programa que tenha
herdado o número.
"""
from __future__ import annotations

import hashlib
import os
from datetime import datetime

from ..normalizacao import texto_seguro
from .arquivos import ErroFerramenta
from .coleta import Amostra, Coletor, Processo
from .sinais import classificar, sinais_do_processo

LIMITE_PADRAO = 25
MAX_CONEXOES_DETALHE = 20
MAX_HASH_BYTES = 300 * 1024 * 1024
ORDENACOES = ("cpu", "memoria", "gpu", "nome")


def _mb(v: float) -> str:
    return f"{v / 1024:.1f} GB" if v >= 1024 else f"{v:.0f} MB"


def descrever_assinatura(p: Processo) -> str:
    a = p.assinatura
    return {"valida": f"assinado por {texto_seguro(a.assinante or '?', 80)}",
            "sem_assinatura": "SEM assinatura digital",
            "invalida": "assinatura INVÁLIDA",
            }.get(a.status, "assinatura não verificada")


def linha_resumida(p: Processo, marcador: str = "") -> str:
    nome = texto_seguro(p.nome or "?", 60) + (" (o próprio Nomad)" if p.do_nomad else "")
    partes = [f"PID {p.pid}", nome, f"CPU {p.cpu:.0f}%", f"RAM {_mb(p.ram_mb)}"]
    if p.gpu is not None and p.gpu >= 1:
        partes.append(f"GPU {p.gpu:.0f}%")
    partes.append(descrever_assinatura(p))
    partes.append(texto_seguro(p.exe, 200) if p.exe else "(caminho protegido pelo Windows)")
    return (marcador + " " if marcador else "") + " · ".join(partes)


def _cabecalho(a: Amostra) -> list[str]:
    linhas = [f"{len(a.processos)} processos · CPU total {a.cpu_total:.0f}% ({a.n_cpus} núcleos) · "
              f"RAM em uso {a.ram_usada_pct:.0f}% de {_mb(a.ram_total_mb)} · amostra de {a.segundos:.0f} s"]
    if a.ocioso_s is not None:
        linhas.append(f"Usuário sem mexer no PC há {a.ocioso_s / 60:.0f} min" if a.ocioso_s >= 60
                      else "Usuário usando o PC agora")
    for aviso in a.avisos:
        linhas.append(f"Aviso: {aviso}")
    return linhas


def avaliar(amostra: Amostra, pasta_windows: str) -> dict[int, tuple[str | None, list]]:
    return {p.pid: (classificar(s := sinais_do_processo(p, amostra, pasta_windows)), s) for p in amostra.processos}


def listar(coletor: Coletor, ordenar: str | None = None, limite: int | None = None, filtro: str | None = None) -> str:
    ordenar = ordenar if ordenar in ORDENACOES else "cpu"
    limite = max(1, min(int(limite or LIMITE_PADRAO), 100))
    a = coletor.amostrar(1.0)
    avaliacao = avaliar(a, coletor.pasta_windows)
    procs = a.processos
    if filtro:
        f = filtro.casefold()
        procs = [p for p in procs if f in (p.nome or "").casefold() or f in (p.exe or "").casefold()]
    chave = {"cpu": lambda p: (-p.cpu, -p.ram_mb), "memoria": lambda p: -p.ram_mb,
             "gpu": lambda p: -(p.gpu or 0), "nome": lambda p: (p.nome or "").casefold()}[ordenar]
    procs = sorted(procs, key=chave)
    linhas = _cabecalho(a)
    linhas.append(f"Ordenado por {ordenar}" + (f", filtro '{texto_seguro(filtro, 60)}'" if filtro else "")
                  + f": mostrando {min(limite, len(procs))} de {len(procs)}.")
    for p in procs[:limite]:
        classe, sinais = avaliacao[p.pid]
        marca = {"suspeito": "[SUSPEITO]", "atencao": "[ATENÇÃO]"}.get(classe or "", "")
        linhas.append(linha_resumida(p, marca))
        if classe:
            linhas.append("    sinais: " + "; ".join(s.texto for s in sinais))
    fora = [p for p in a.processos if avaliacao[p.pid][0] == "suspeito" and p not in procs[:limite]]
    if fora:
        linhas.append(f"Fora da lista acima, {len(fora)} processo(s) com sinais suspeitos:")
        for p in fora[:10]:
            linhas.append(linha_resumida(p, "[SUSPEITO]"))
            linhas.append("    sinais: " + "; ".join(s.texto for s in avaliacao[p.pid][1]))
    linhas.append("Sinais são indícios, não confirmação. Use processos.detalhes para ver um processo inteiro.")
    return "\n".join(linhas)


def _sha256(caminho: str) -> str | None:
    try:
        if os.path.getsize(caminho) > MAX_HASH_BYTES:
            return None
        h = hashlib.sha256()
        with open(caminho, "rb") as f:
            for bloco in iter(lambda: f.read(1024 * 1024), b""):
                h.update(bloco)
        return h.hexdigest()
    except OSError:
        return None


def detalhes(coletor: Coletor, pid: int) -> str:
    a = coletor.amostrar(1.0)
    mapa = a.por_pid()
    p = mapa.get(pid)
    if p is None:
        raise ErroFerramenta(f"não existe processo com PID {pid} (pode já ter sido encerrado)")
    sinais = sinais_do_processo(p, a, coletor.pasta_windows)
    classe = classificar(sinais)
    linhas = [f"Processo {texto_seguro(p.nome or '?', 80)} (PID {p.pid})"]
    linhas.append("  Executável: " + (texto_seguro(p.exe, 300) if p.exe else "não foi possível ler (protegido)"))
    linhas.append("  Assinatura: " + descrever_assinatura(p))
    if p.exe:
        sha = _sha256(p.exe)
        if sha:
            linhas.append(f"  SHA-256: {sha}")
    if p.criado_em:
        linhas.append(f"  Iniciado em: {datetime.fromtimestamp(p.criado_em):%d/%m/%Y %H:%M:%S}")
    cadeia, atual, vistos = [], p, {p.pid}
    while atual.ppid is not None and atual.ppid not in vistos and len(cadeia) < 4:
        pai = mapa.get(atual.ppid)
        if pai is None:
            cadeia.append(f"PID {atual.ppid} (já encerrado)")
            break
        cadeia.append(f"{texto_seguro(pai.nome or '?', 60)} (PID {pai.pid})")
        vistos.add(pai.pid)
        atual = pai
    if cadeia:
        linhas.append("  Aberto por: " + " ← ".join(cadeia))
    linhas.append("  Linha de comando: " + (texto_seguro(p.linha_de_comando, 1500) if p.cmdline is not None
                                            else "não foi possível ler (outro usuário ou protegido)"))
    uso = f"  Uso: CPU {p.cpu:.0f}% · RAM {_mb(p.ram_mb)}"
    if p.gpu is not None:
        uso += f" · GPU {p.gpu:.0f}%"
    if p.escrita_bps is not None:
        uso += f" · gravando {p.escrita_bps / (1024 * 1024):.1f} MB/s"
    linhas.append(uso)
    remotas = [c for c in p.conexoes if c.remoto_ip]
    escutando = [c for c in p.conexoes if c.estado == "LISTEN"]
    if remotas:
        linhas.append(f"  Conexões de rede ({len(remotas)}):")
        for c in remotas[:MAX_CONEXOES_DETALHE]:
            linhas.append(f"    {c.remoto_ip}:{c.remoto_porta} ({c.estado.lower()})")
        if len(remotas) > MAX_CONEXOES_DETALHE:
            linhas.append(f"    ... e mais {len(remotas) - MAX_CONEXOES_DETALHE}")
    else:
        linhas.append("  Conexões de rede: nenhuma no momento")
    if escutando:
        linhas.append("  Esperando conexões nas portas: " + ", ".join(sorted({str(c.local_porta) for c in escutando})))
    if sinais:
        linhas.append(f"  Classificação preliminar: {classe.upper() if classe else 'sem sinais relevantes'}")
        for s in sinais:
            linhas.append(f"    - {'[forte] ' if s.forte else ''}{s.texto}")
    else:
        linhas.append("  Nenhum sinal suspeito encontrado.")
    for aviso in a.avisos:
        linhas.append(f"  Aviso: {aviso}")
    return "\n".join(linhas)


def encerrar(pid: int) -> str:
    """Encerra o processo (o porteiro já classificou, confirmou e revalidou)."""
    try:
        import psutil
    except ImportError:
        raise ErroFerramenta("o psutil não está disponível neste Nomad") from None
    try:
        p = psutil.Process(pid)
        nome = p.name()
        p.terminate()
        try:
            p.wait(5)
        except psutil.TimeoutExpired:
            p.kill()
            p.wait(5)
    except psutil.NoSuchProcess:
        raise ErroFerramenta(f"o processo {pid} já não existe") from None
    except psutil.AccessDenied:
        raise ErroFerramenta("o Windows não deixou encerrar este processo: provavelmente precisa rodar o Nomad "
                             "como administrador") from None
    except psutil.TimeoutExpired:
        raise ErroFerramenta("o processo não terminou a tempo; ele pode estar travado ou protegido") from None
    except OSError as e:
        raise ErroFerramenta(f"não foi possível encerrar ({e.strerror or e})") from None
    return f"Processo {texto_seguro(nome, 80)} (PID {pid}) encerrado. Isso não pode ser desfeito; se ele voltar " \
           f"sozinho, algo está reabrindo o programa (persistência)."
