"""
Coleta de informações dos processos (somente leitura).

- psutil (que vai junto no Python portátil): lista, CPU, RAM, caminho, pai,
  linha de comando, gravação em disco e conexões de rede.
- PowerShell do próprio Windows, com um script FIXO deste arquivo: assinatura
  digital dos executáveis (Get-AuthenticodeSignature, que entende também as
  assinaturas por catálogo da Microsoft) e uso de GPU por processo (contadores
  do Windows). Os caminhos vão para o script por um arquivo JSON, nunca
  colados no texto do comando: um nome de arquivo malicioso não vira código.
- Tempo ocioso do usuário (GetLastInputInfo): há quanto tempo ninguém mexe
  no mouse ou no teclado.

Nada aqui altera o sistema. Qualquer falha vira um aviso, nunca um travamento:
o que não deu para ler aparece como "não verificado".
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import subprocess
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Protocol

TEMPO_MAXIMO_POWERSHELL = 90          # segundos
MAX_CAMINHOS_ASSINATURA = 400


@dataclass(frozen=True)
class Conexao:
    remoto_ip: str
    remoto_porta: int
    local_porta: int
    estado: str                       # ESTABLISHED, SYN_SENT, LISTEN...


@dataclass(frozen=True)
class Assinatura:
    status: str                       # "valida" | "sem_assinatura" | "invalida" | "nao_verificada"
    assinante: str = ""
    do_windows: bool = False          # binário do sistema operacional (IsOSBinary)

    @property
    def microsoft(self) -> bool:
        return self.status == "valida" and (self.do_windows or "microsoft" in self.assinante.casefold())


SEM_VERIFICACAO = Assinatura("nao_verificada")


@dataclass(frozen=True)
class Processo:
    pid: int
    nome: str
    exe: str | None                   # None: o Windows não deixou ler
    ppid: int | None
    criado_em: float | None
    cmdline: tuple[str, ...] | None   # None: sem acesso
    cpu: float                        # % da máquina inteira durante a amostra
    ram_mb: float
    gpu: float | None = None          # % (None: não medido)
    escrita_bps: float | None = None  # bytes gravados por segundo durante a amostra
    conexoes: tuple[Conexao, ...] = ()
    assinatura: Assinatura = SEM_VERIFICACAO
    do_nomad: bool = False            # o próprio Nomad ou o motor de IA que ele abriu

    @property
    def linha_de_comando(self) -> str:
        return " ".join(self.cmdline or ())


@dataclass
class Amostra:
    processos: list[Processo]
    segundos: float
    n_cpus: int
    cpu_total: float                  # % da máquina
    ram_total_mb: float
    ram_usada_pct: float
    ocioso_s: float | None            # há quanto tempo o usuário não mexe no PC
    gpu_medida: bool
    assinaturas_verificadas: bool
    avisos: list[str] = field(default_factory=list)

    def por_pid(self) -> dict[int, Processo]:
        return {p.pid: p for p in self.processos}


class Coletor(Protocol):
    pasta_windows: str

    def amostrar(self, segundos: float = 1.0, assinaturas: bool = True, gpu: bool = True) -> Amostra: ...


# ---------------------------------------------------------------------------
# Windows: assinatura e GPU pelo PowerShell (script fixo)
# ---------------------------------------------------------------------------
SCRIPT_POWERSHELL = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$entrada = Get-Content -Raw -Encoding UTF8 -LiteralPath $env:NOMAD_ENTRADA | ConvertFrom-Json
function LerGpu {
  $r = @{}
  foreach ($e in (Get-CimInstance -ClassName Win32_PerfRawData_GPUPerformanceCounters_GPUEngine)) {
    if ($e.Name -match '^pid_(\d+)_.*engtype_(.+)$') {
      $k = $matches[1] + '|' + $matches[2]
      $r[$k] = [double]$r[$k] + [double]$e.RunningTime
    }
  }
  return $r
}
$saida = @{ assinaturas = @(); gpu = @{}; gpu_ok = $false }
if ($entrada.gpu) { $g1 = LerGpu; $t1 = [DateTime]::UtcNow }
foreach ($c in $entrada.caminhos) {
  $s = Get-AuthenticodeSignature -LiteralPath $c
  $nome = ''
  if ($s -and $s.SignerCertificate) {
    $nome = $s.SignerCertificate.GetNameInfo([System.Security.Cryptography.X509Certificates.X509NameType]::SimpleName, $false)
  }
  $saida.assinaturas += ,@{ caminho = $c; status = [string]$s.Status; assinante = [string]$nome; so = [bool]$s.IsOSBinary }
}
if ($entrada.gpu) {
  $resto = [double]$entrada.segundos - ([DateTime]::UtcNow - $t1).TotalSeconds
  if ($resto -gt 0) { Start-Sleep -Milliseconds ([int]($resto * 1000)) }
  $g2 = LerGpu
  $dt = ([DateTime]::UtcNow - $t1).TotalSeconds * 10000000.0
  $por = @{}
  if ($g1.Count -gt 0 -and $dt -gt 0) {
    $saida.gpu_ok = $true
    foreach ($k in $g2.Keys) {
      if ($g1.ContainsKey($k)) {
        $id = $k.Split('|')[0]
        $v = 100.0 * ($g2[$k] - $g1[$k]) / $dt
        if ($v -gt [double]$por[$id]) { $por[$id] = [math]::Round([math]::Min($v, 100.0), 1) }
      }
    }
  }
  $saida.gpu = $por
}
$saida | ConvertTo-Json -Depth 5 -Compress
"""

_STATUS = {"valid": "valida", "notsigned": "sem_assinatura", "hashmismatch": "invalida",
           "nottrusted": "invalida", "notsupportedfileformat": "nao_verificada", "incompatible": "nao_verificada"}


def _pasta_windows() -> str:
    if os.name != "nt":
        return ""
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    ctypes.WinDLL("kernel32").GetSystemWindowsDirectoryW(buf, 32768)
    return buf.value


def _powershell() -> Path:
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    ctypes.WinDLL("kernel32").GetSystemDirectoryW(buf, 32768)
    return Path(buf.value) / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def ambiente_powershell(extra: dict[str, str]) -> dict[str, str]:
    """Ambiente para o Windows PowerShell 5.1, sem o PSModulePath herdado.

    Se o Nomad for aberto a partir de um terminal PowerShell 7, o PSModulePath herdado aponta para os
    módulos do PowerShell 7. O 5.1 tenta carregar o Microsoft.PowerShell.Security de lá, falha em silêncio
    e o Get-AuthenticodeSignature some: toda assinatura viraria "não verificada". Sem a variável, o 5.1
    monta sozinho o caminho padrão dele.
    """
    ambiente = {k: v for k, v in os.environ.items() if k.casefold() != "psmodulepath"}
    ambiente.update(extra)
    return ambiente


def interpretar_saida_powershell(texto: str) -> tuple[dict[str, Assinatura], dict[int, float] | None]:
    """Converte o JSON do script em assinaturas por caminho (casefold) e GPU por PID."""
    try:
        dados = json.loads(texto)
    except ValueError:
        return {}, None
    if not isinstance(dados, dict):
        return {}, None
    assinaturas: dict[str, Assinatura] = {}
    lista = dados.get("assinaturas")
    if isinstance(lista, dict):
        lista = [lista]
    for item in lista if isinstance(lista, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("caminho"), str):
            continue
        status = _STATUS.get(str(item.get("status", "")).casefold(), "nao_verificada")
        assinaturas[item["caminho"].casefold()] = Assinatura(status, str(item.get("assinante") or "")[:200],
                                                             bool(item.get("so")))
    gpu = None
    if dados.get("gpu_ok") and isinstance(dados.get("gpu"), dict):
        gpu = {}
        for k, v in dados["gpu"].items():
            try:
                gpu[int(k)] = max(0.0, min(100.0, float(v)))
            except (TypeError, ValueError):
                continue
    return assinaturas, gpu


class _PowerShell:
    """Roda o script fixo. Os dados entram por um arquivo JSON temporário."""

    def __init__(self, pasta_trabalho: Path) -> None:
        self.pasta = Path(pasta_trabalho)

    def rodar(self, caminhos: list[str], segundos_gpu: float | None) -> tuple[dict[str, Assinatura], dict[int, float] | None]:
        self.pasta.mkdir(parents=True, exist_ok=True)
        entrada = self.pasta / f"ps_{secrets.token_hex(6)}.json"
        entrada.write_text(json.dumps({"caminhos": caminhos, "gpu": segundos_gpu is not None,
                                       "segundos": segundos_gpu or 0}, ensure_ascii=False), encoding="utf-8")
        try:
            r = subprocess.run(
                [str(_powershell()), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-EncodedCommand", base64.b64encode(SCRIPT_POWERSHELL.encode("utf-16-le")).decode("ascii")],
                capture_output=True, timeout=TEMPO_MAXIMO_POWERSHELL, stdin=subprocess.DEVNULL,
                env=ambiente_powershell({"NOMAD_ENTRADA": str(entrada)}),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return interpretar_saida_powershell(r.stdout.decode("utf-8", errors="replace").strip().lstrip("﻿"))
        except (OSError, subprocess.TimeoutExpired):
            return {}, None
        finally:
            try:
                entrada.unlink()
            except OSError:
                pass


def _ocioso_windows() -> float | None:
    try:
        import ctypes
        from ctypes import wintypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
        if not ctypes.WinDLL("user32").GetLastInputInfo(ctypes.byref(info)):
            return None
        agora = ctypes.WinDLL("kernel32").GetTickCount() & 0xFFFFFFFF
        return ((agora - info.dwTime) & 0xFFFFFFFF) / 1000.0
    except (OSError, AttributeError):
        return None


# ---------------------------------------------------------------------------
# Coletor real (psutil)
# ---------------------------------------------------------------------------
class ColetorPsutil:
    def __init__(self, pasta_trabalho: Path, pasta_windows: str | None = None) -> None:
        import psutil
        self._ps = psutil
        self.pasta_windows = pasta_windows if pasta_windows is not None else _pasta_windows()
        self._powershell = _PowerShell(pasta_trabalho) if os.name == "nt" else None
        self._cache_assinaturas: dict[tuple, Assinatura] = {}
        self._trava = threading.Lock()

    @staticmethod
    def _chave_arquivo(caminho: str) -> tuple | None:
        try:
            st = os.stat(caminho)
        except OSError:
            return None
        return (caminho.casefold(), st.st_size, st.st_mtime_ns)

    def _conexoes(self) -> tuple[dict[int, list[Conexao]], str | None]:
        ps = self._ps
        por_pid: dict[int, list[Conexao]] = {}
        try:
            for c in ps.net_connections(kind="inet"):
                if c.pid is None:
                    continue
                remoto = c.raddr if c.raddr else None
                por_pid.setdefault(c.pid, []).append(Conexao(
                    remoto.ip if remoto else "", int(remoto.port) if remoto else 0,
                    int(c.laddr.port) if c.laddr else 0, str(c.status or "")))
        except (ps.AccessDenied, OSError):
            return {}, "as conexões de rede não puderam ser lidas (falta de permissão)"
        return por_pid, None

    def amostrar(self, segundos: float = 1.0, assinaturas: bool = True, gpu: bool = True) -> Amostra:
        ps = self._ps
        segundos = max(0.5, float(segundos))
        avisos: list[str] = []
        brutos: list[tuple] = []
        for p in ps.process_iter():
            try:
                with p.oneshot():
                    nome = p.name()
                    try:
                        exe = p.exe() or None
                    except (ps.AccessDenied, OSError):
                        exe = None
                    try:
                        cmd = tuple(p.cmdline())
                    except (ps.AccessDenied, ps.ZombieProcess, OSError):
                        cmd = None
                    try:
                        ram = p.memory_info().rss / (1024 * 1024)
                    except (ps.AccessDenied, OSError):
                        ram = 0.0
                    try:
                        escrita = p.io_counters().write_bytes
                    except (ps.AccessDenied, AttributeError, OSError):
                        escrita = None
                    try:
                        criado = p.create_time()
                    except (ps.AccessDenied, OSError):
                        criado = None
                    try:
                        ppid = p.ppid()
                    except (ps.AccessDenied, OSError):
                        ppid = None
                    try:
                        p.cpu_percent(None)            # primeira leitura: zera o contador
                    except (ps.AccessDenied, OSError):
                        pass
                brutos.append((p, nome, exe, cmd, ram, escrita, criado, ppid))
            except (ps.NoSuchProcess, ps.AccessDenied, OSError):
                continue

        # Assinaturas + GPU no PowerShell, em paralelo com a espera da amostra de CPU.
        caminhos: list[str] = []
        sigs: dict[str, Assinatura] = {}
        if assinaturas and self._powershell is not None:
            vistos = set()
            for b in brutos:
                exe = b[2]
                if not exe or exe.casefold() in vistos:
                    continue
                vistos.add(exe.casefold())
                chave = self._chave_arquivo(exe)
                if chave is not None and chave in self._cache_assinaturas:
                    sigs[exe.casefold()] = self._cache_assinaturas[chave]
                elif len(caminhos) < MAX_CAMINHOS_ASSINATURA:
                    caminhos.append(exe)
        resultado_ps: dict = {}
        thread = None
        if self._powershell is not None and (caminhos or gpu):
            def trabalho() -> None:
                resultado_ps["r"] = self._powershell.rodar(caminhos, segundos if gpu else None)
            thread = threading.Thread(target=trabalho, name="nomad-powershell", daemon=True)
            thread.start()

        inicio = time.monotonic()
        time.sleep(segundos)
        decorrido = time.monotonic() - inicio
        n_cpus = ps.cpu_count() or 1
        conexoes, aviso_con = self._conexoes()
        if aviso_con:
            avisos.append(aviso_con)

        processos: list[Processo] = []
        for (p, nome, exe, cmd, ram, escrita, criado, ppid) in brutos:
            try:
                cpu = 0.0 if p.pid == 0 else p.cpu_percent(None) / n_cpus   # PID 0 = "ociosidade" do Windows
            except (ps.NoSuchProcess, ps.AccessDenied, OSError):
                cpu = 0.0
            taxa = None
            if escrita is not None:
                try:
                    taxa = max(0.0, (p.io_counters().write_bytes - escrita) / max(decorrido, 0.001))
                except (ps.NoSuchProcess, ps.AccessDenied, AttributeError, OSError):
                    taxa = None
            processos.append(Processo(p.pid, nome, exe, ppid, criado, cmd, round(cpu, 1), round(ram, 1),
                                      None, taxa, tuple(conexoes.get(p.pid, ()))))

        gpu_por_pid = None
        if thread is not None:
            thread.join(TEMPO_MAXIMO_POWERSHELL)
            novas, gpu_por_pid = resultado_ps.get("r", ({}, None))
            for exe in caminhos:
                a = novas.get(exe.casefold())
                if a is not None:
                    sigs[exe.casefold()] = a
                    chave = self._chave_arquivo(exe)
                    if chave is not None:
                        with self._trava:
                            self._cache_assinaturas[chave] = a
        verificou = bool(sigs) or not caminhos
        if assinaturas and (self._powershell is None or not verificou):
            avisos.append("as assinaturas digitais não puderam ser verificadas")
        if gpu and gpu_por_pid is None:
            avisos.append("o uso de GPU por processo não está disponível neste PC")

        eu = os.getpid()
        processos = [replace(p, gpu=(gpu_por_pid.get(p.pid, 0.0) if gpu_por_pid is not None else None),
                             assinatura=sigs.get((p.exe or "").casefold(), SEM_VERIFICACAO),
                             do_nomad=p.pid == eu or p.ppid == eu)
                     for p in processos]
        try:
            mem = ps.virtual_memory()
            ram_total, ram_pct = mem.total / (1024 * 1024), mem.percent
        except OSError:
            ram_total, ram_pct = 0.0, 0.0
        cpu_total = min(100.0, sum(p.cpu for p in processos))
        return Amostra(processos, round(decorrido, 1), n_cpus, round(cpu_total, 1), round(ram_total),
                       ram_pct, _ocioso_windows() if os.name == "nt" else None,
                       gpu_por_pid is not None, assinaturas and self._powershell is not None and verificou, avisos)


def coletor_padrao(pasta_trabalho: Path) -> Coletor | None:
    try:
        return ColetorPsutil(pasta_trabalho)
    except ImportError:
        return None
