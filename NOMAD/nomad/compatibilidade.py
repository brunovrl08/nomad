"""
Leitura do compatibilidade.json (gerado pelo verificar_pc.bat) e execução
automática do verificador quando o arquivo não existe ou está velho.

O arquivo fica em pcs/<id>/, que qualquer programa do PC consegue gravar.
Por isso ele é tratado como DADO NÃO CONFIÁVEL: cada campo é conferido e,
se vier estranho, vira "não detectado" (o que leva à versão mais segura).
O pior que um arquivo adulterado consegue é escolher uma versão que não roda
bem; aí o Nomad desce de versão.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from .versoes import Hardware

NOME_ARQUIVO = "compatibilidade.json"
VALIDADE = timedelta(days=30)
TEMPO_MAXIMO_VERIFICADOR = 90       # segundos
TAMANHO_MAXIMO = 256 * 1024
_ID_VALIDO = re.compile(r"^pc-[0-9a-f]{16}$")


@dataclass(frozen=True)
class Compatibilidade:
    hardware: Hardware
    gerado_em: datetime | None
    nao_detectado: tuple[str, ...]
    alertas: tuple[str, ...]
    origem: str                    # "arquivo" | "vazio"


def _num(v: object, maximo: float) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= maximo:
        return None
    return float(v)


def _bool(v: object) -> bool | None:
    return v if isinstance(v, bool) else None


def _texto(v: object, maximo: int = 120) -> str | None:
    if not isinstance(v, str):
        return None
    limpo = "".join(c for c in v if c.isprintable()).strip()[:maximo]
    return limpo or None


def _lista_textos(v: object) -> tuple[str, ...]:
    if not isinstance(v, list):
        return ()
    return tuple(t for t in (_texto(x, 200) for x in v[:30]) if t)


def compatibilidade_de_dict(dados: object) -> Compatibilidade:
    d = dados if isinstance(dados, dict) else {}
    win = d.get("windows") if isinstance(d.get("windows"), dict) else {}
    ram = d.get("ram") if isinstance(d.get("ram"), dict) else {}
    cpu = d.get("cpu") if isinstance(d.get("cpu"), dict) else {}
    gpus = d.get("gpus") if isinstance(d.get("gpus"), list) else []

    melhor_nome, melhor_vram, nvidia = None, None, False
    for g in gpus[:16]:
        if not isinstance(g, dict) or _bool(g.get("dedicada")) is not True:
            continue
        vram = _num(g.get("vram_gb"), 1024)
        if vram is None:
            continue
        if _texto(g.get("fabricante"), 20) == "NVIDIA":
            nvidia = True
        if melhor_vram is None or vram > melhor_vram:
            melhor_nome, melhor_vram = _texto(g.get("nome")), vram

    gerado = None
    if isinstance(d.get("gerado_em"), str):
        try:
            gerado = datetime.fromisoformat(d["gerado_em"])
            if gerado.tzinfo is not None:
                gerado = gerado.astimezone().replace(tzinfo=None)
        except ValueError:
            gerado = None

    hw = Hardware(
        windows_compativel=_bool(win.get("compativel")),
        ram_total_gb=_num(ram.get("total_gb"), 16384),
        ram_livre_gb=_num(ram.get("livre_gb"), 16384),
        vram_gb=melhor_vram,
        gpu_nome=melhor_nome,
        nvidia=nvidia,
        avx=_bool(cpu.get("avx")),
        avx2=_bool(cpu.get("avx2")),
    )
    return Compatibilidade(hw, gerado, _lista_textos(d.get("nao_detectado")), _lista_textos(d.get("alertas")),
                           "arquivo" if d else "vazio")


def carregar(pasta_pc: Path) -> Compatibilidade | None:
    p = Path(pasta_pc) / NOME_ARQUIVO
    try:
        if p.is_symlink() or p.stat().st_size > TAMANHO_MAXIMO:
            return None
        dados = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(dados, dict):
        return None
    return compatibilidade_de_dict(dados)


def _pasta_system32() -> Path:
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    if not ctypes.WinDLL("kernel32").GetSystemDirectoryW(buf, 32768):
        raise OSError("System32 não encontrado")
    return Path(buf.value)


def executar_verificador(raiz: Path, id_pc: str) -> tuple[bool, str]:
    """Roda o verificar_pc.bat em modo silencioso, gravando em pcs/<id_pc>/."""
    if os.name != "nt":
        return False, "o verificador só roda no Windows"
    if not _ID_VALIDO.match(id_pc):
        return False, "ID do PC inválido"
    bat = Path(raiz) / "verificar_pc.bat"
    if not bat.is_file():
        return False, "verificar_pc.bat não encontrado"
    # Sem o PSModulePath herdado: se o Nomad foi aberto de um terminal PowerShell 7, o Windows PowerShell
    # do verificador carregaria módulos incompatíveis e perderia o Get-CimInstance (ver coleta.ambiente_powershell).
    ambiente = {k: v for k, v in os.environ.items() if k.casefold() != "psmodulepath"}
    ambiente["NOMAD_ID_PC"] = id_pc
    try:
        r = subprocess.run([str(_pasta_system32() / "cmd.exe"), "/d", "/c", str(bat), "/silencioso"],
                           cwd=str(raiz), env=ambiente, capture_output=True, timeout=TEMPO_MAXIMO_VERIFICADOR)
    except subprocess.TimeoutExpired:
        return False, "o verificador demorou demais"
    except OSError as e:
        return False, f"não foi possível rodar o verificador: {e}"
    if r.returncode != 0:
        saida = (r.stdout + r.stderr).decode("utf-8", errors="replace").strip()
        return False, f"o verificador terminou com erro {r.returncode}: {saida[-300:]}"
    return True, ""


def detectar_avx() -> tuple[bool | None, bool | None]:
    """AVX e AVX2 direto pelo Windows (IsProcessorFeaturePresent). (None, None) se não der para saber."""
    if os.name != "nt":
        return None, None
    try:
        import ctypes
        k = ctypes.WinDLL("kernel32")
        if not k.IsProcessorFeaturePresent(10):     # SSE2 existe em todo processador de 64 bits
            return None, None                       # se veio "não", a detecção não é confiável
        avx, avx2 = bool(k.IsProcessorFeaturePresent(39)), bool(k.IsProcessorFeaturePresent(40))
        build = sys.getwindowsversion().build
    except (OSError, AttributeError):
        return None, None
    if not avx and not avx2 and build < 19041:     # Windows 10 antigo não conhece esses códigos
        return None, None
    return avx, avx2


def _completar(compat: Compatibilidade) -> Compatibilidade:
    """O Python confere o AVX/AVX2 por conta própria: é mais confiável que o arquivo (que qualquer um grava)."""
    avx, avx2 = detectar_avx()
    if avx2 is None:
        return compat
    hw = replace(compat.hardware, avx=avx, avx2=avx2)
    nd = tuple(n for n in compat.nao_detectado if "AVX" not in n)
    return replace(compat, hardware=hw, nao_detectado=nd)


def obter(raiz: Path, pasta_pc: Path, id_pc: str, mostrar: Callable[[str], None],
          forcar: bool = False) -> Compatibilidade:
    """Lê o compatibilidade.json; se não existir, estiver velho ou inválido, roda o verificador."""
    atual = None if forcar else carregar(pasta_pc)
    velho = atual is not None and (atual.gerado_em is None or datetime.now() - atual.gerado_em > VALIDADE)
    if atual is not None and not velho:
        return _completar(atual)
    mostrar("Verificando o hardware deste PC (poucos segundos)...")
    ok, erro = executar_verificador(raiz, id_pc)
    if ok:
        novo = carregar(pasta_pc)
        if novo is not None:
            return _completar(novo)
        erro = "o verificador não gerou o compatibilidade.json"
    if atual is not None:
        mostrar(f"Aviso: {erro}. Usando a verificação anterior.")
        return _completar(atual)
    mostrar(f"Aviso: {erro}. Hardware tratado como não detectado (versão mais segura).")
    return _completar(Compatibilidade(Hardware(), None, ("verificação de hardware",), (), "vazio"))
