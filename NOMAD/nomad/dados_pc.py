"""
Dados do PC para a tela Início do aplicativo (versão 8.0).

Só LEITURA: nada aqui muda o PC, pede administrador ou usa a internet.
Não é uma ferramenta do LLM (a IA não chama este módulo); é só o painel da tela
Início, então não passa pelo porteiro.

O que mostra: uso do processador, da placa de vídeo, da memória RAM e do disco
do Windows, o nome do processador, há quanto tempo o PC está ligado, se há rede
conectada e quantos processos estão rodando. O que não der para medir fica como
None, e a tela mostra "não detectado". Nenhuma leitura pode travar a janela:
cada uma tem tratamento de erro, e o nvidia-smi tem tempo máximo.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

TEMPO_MAXIMO_NVIDIA_S = 3
INTERVALO_NVIDIA_S = 5            # o nvidia-smi é mais lento: lido de 5 em 5 segundos
SEM_JANELA = 0x08000000           # CREATE_NO_WINDOW: o nvidia-smi não pisca um terminal na tela


@dataclass
class Uso:
    """Um medidor da tela Início: valor usado, total e a fração (0 a 1)."""
    usado: float | None = None
    total: float | None = None
    fracao: float | None = None


@dataclass
class DadosPC:
    cpu: Uso = field(default_factory=Uso)                 # fração de 0 a 1
    cpu_nome: str | None = None
    nucleos: int | None = None
    gpu: Uso = field(default_factory=Uso)                 # usado/total em GB de memória de vídeo
    gpu_uso: float | None = None                          # fração de 0 a 1 (só NVIDIA)
    gpu_nome: str | None = None
    ram: Uso = field(default_factory=Uso)                 # GB
    disco: Uso = field(default_factory=Uso)               # GB
    disco_letra: str = "C:"
    sistema: str | None = None
    ligado_ha_s: float | None = None
    rede: bool | None = None                              # há uma conexão de rede ativa (não testa a internet)
    processos: int | None = None


def _psutil():
    try:
        import psutil                                     # vai junto com o Nomad (nomad/_libs)
        return psutil
    except Exception:  # noqa: BLE001 — sem psutil: tudo o que depende dele fica "não detectado"
        return None


def _gb(bytes_: float) -> float:
    return bytes_ / (1024 ** 3)


def nome_do_processador() -> str | None:
    """Nome comercial (ex.: "AMD Ryzen 5 5600 6-Core Processor"), lido do registro do Windows."""
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as chave:
                valor, _ = winreg.QueryValueEx(chave, "ProcessorNameString")
                return " ".join(str(valor).split())[:80] or None
        except OSError:
            return None
    try:
        for linha in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace").splitlines():
            if linha.lower().startswith("model name"):
                return " ".join(linha.split(":", 1)[1].split())[:80] or None
    except OSError:
        pass
    return platform.processor() or None


def ler_nvidia(executar=subprocess.run) -> tuple[str | None, float | None, float | None, float | None]:
    """(nome, uso de 0 a 1, memória usada em GB, memória total em GB) pelo nvidia-smi; tudo None sem NVIDIA."""
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return None, None, None, None
    try:
        r = executar([exe, "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                      "--format=csv,noheader,nounits"], capture_output=True, text=True,
                     timeout=TEMPO_MAXIMO_NVIDIA_S, creationflags=SEM_JANELA if os.name == "nt" else 0)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None, None, None, None
    if r.returncode != 0 or not r.stdout.strip():
        return None, None, None, None
    return interpretar_nvidia(r.stdout)


def interpretar_nvidia(saida: str) -> tuple[str | None, float | None, float | None, float | None]:
    """Primeira placa da saída CSV do nvidia-smi (valores fora do esperado viram None)."""
    partes = [p.strip() for p in saida.strip().splitlines()[0].split(",")]
    if len(partes) != 4:
        return None, None, None, None
    nome = partes[0][:80] or None

    def num(texto: str, maximo: float) -> float | None:
        try:
            v = float(texto)
        except ValueError:
            return None
        return v if 0 <= v <= maximo else None

    uso = num(partes[1], 100)
    usado = num(partes[2], 1024 * 1024)
    total = num(partes[3], 1024 * 1024)
    return (nome, uso / 100 if uso is not None else None,
            usado / 1024 if usado is not None else None, total / 1024 if total is not None else None)


def _fracao(usado: float | None, total: float | None) -> float | None:
    if usado is None or not total:
        return None
    return max(0.0, min(1.0, usado / total))


class Coletor:
    """Lê os dados do PC. Chamado de 2 em 2 segundos numa tarefa separada da janela."""

    def __init__(self, gpu_nome: str | None = None, vram_gb: float | None = None, ler_gpu=ler_nvidia,
                 relogio=time.monotonic) -> None:
        self.ps = _psutil()
        self.ler_gpu = ler_gpu
        self.relogio = relogio
        self.cpu_nome = nome_do_processador()
        self.gpu_nome_conhecido = gpu_nome          # do verificador de compatibilidade (também AMD e Intel)
        self.vram_gb = vram_gb
        self._gpu_cache: tuple = (None, None, None, None)
        self._gpu_em: float | None = None
        if self.ps is not None:
            try:
                self.ps.cpu_percent(interval=None)   # a primeira leitura sempre dá 0: descartada
            except Exception:  # noqa: BLE001
                pass

    def coletar(self) -> DadosPC:
        d = DadosPC(cpu_nome=self.cpu_nome)
        d.sistema = _sistema()
        letra = os.environ.get("SystemDrive", "C:") if os.name == "nt" else "/"
        d.disco_letra = letra if os.name == "nt" else "/"
        try:
            u = shutil.disk_usage(letra + ("\\" if os.name == "nt" else ""))
            d.disco = Uso(_gb(u.used), _gb(u.total), _fracao(u.used, u.total))
        except OSError:
            pass
        ps = self.ps
        if ps is not None:
            for leitura in (self._cpu, self._ram, self._ligado, self._rede, self._processos):
                try:
                    leitura(ps, d)
                except Exception:  # noqa: BLE001 — uma leitura que falha não apaga as outras
                    pass
        self._gpu(d)
        return d

    # -- cada leitura preenche uma parte -------------------------------------
    @staticmethod
    def _cpu(ps, d: DadosPC) -> None:
        d.cpu = Uso(fracao=max(0.0, min(1.0, ps.cpu_percent(interval=None) / 100)))
        d.nucleos = ps.cpu_count(logical=False)

    @staticmethod
    def _ram(ps, d: DadosPC) -> None:
        m = ps.virtual_memory()
        d.ram = Uso(_gb(m.total - m.available), _gb(m.total), _fracao(m.total - m.available, m.total))

    @staticmethod
    def _ligado(ps, d: DadosPC) -> None:
        d.ligado_ha_s = max(0.0, time.time() - ps.boot_time())

    @staticmethod
    def _rede(ps, d: DadosPC) -> None:
        d.rede = any(st.isup for nome, st in ps.net_if_stats().items()
                     if not nome.lower().startswith(("loopback", "lo")))

    @staticmethod
    def _processos(ps, d: DadosPC) -> None:
        d.processos = len(ps.pids())

    def _gpu(self, d: DadosPC) -> None:
        agora = self.relogio()
        if self._gpu_em is None or agora - self._gpu_em >= INTERVALO_NVIDIA_S:
            self._gpu_em = agora
            try:
                self._gpu_cache = self.ler_gpu()
            except Exception:  # noqa: BLE001
                self._gpu_cache = (None, None, None, None)
        nome, uso, usado, total = self._gpu_cache
        d.gpu_nome = nome or self.gpu_nome_conhecido
        d.gpu_uso = uso
        total = total or self.vram_gb
        d.gpu = Uso(usado, total, _fracao(usado, total))


def _sistema() -> str | None:
    if os.name == "nt":
        try:
            import sys
            versao = sys.getwindowsversion()
            nome = "Windows 11" if versao.build >= 22000 else "Windows 10" if versao.major == 10 else "Windows"
            bits = "64 bits" if platform.machine().endswith("64") else "32 bits"
            return f"{nome} · {bits}"
        except Exception:  # noqa: BLE001
            return "Windows"
    return f"{platform.system()} {platform.release()}".strip() or None


# ----------------------------------------------------------- textos da tela --
def duracao(segundos: float | None, ingles: bool = False) -> str:
    """Ex.: "3 h 12 min", "2 dias 4 h"."""
    if segundos is None:
        return "not detected" if ingles else "não detectado"
    m = int(segundos // 60)
    h, m = divmod(m, 60)
    dias, h = divmod(h, 24)
    if dias:
        return f"{dias} {'day' if ingles else 'dia'}{'s' if dias > 1 else ''} {h} h"
    if h:
        return f"{h} h {m} min"
    return f"{m} min"


def gb(valor: float | None, ingles: bool = False) -> str:
    """Ex.: 9.84 → "9,8 GB" (com vírgula em português)."""
    if valor is None:
        return "—"
    texto = f"{valor:.0f}" if valor >= 100 else f"{valor:.1f}"
    return (texto if ingles else texto.replace(".", ",")) + " GB"
