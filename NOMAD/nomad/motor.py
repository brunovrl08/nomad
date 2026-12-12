"""
Motor de IA: liga e desliga o KoboldCpp com o modelo escolhido.

Segurança:
- Antes de ligar, o executável do motor é conferido inteiro contra o manifesto.
- Escuta só em 127.0.0.1 (nenhum outro computador alcança), numa porta
  sorteada, e exige uma chave secreta que muda a cada abertura do Nomad:
  outros programas do PC não conseguem usar a IA.
- Recursos extras do KoboldCpp ficam desligados (só é passado o necessário).
  Quem decide o que a IA pode fazer é o porteiro, não o motor.
- No Windows, o motor entra num "Job Object" que o encerra junto com o Nomad,
  mesmo se a janela for fechada no X (para não ficar ocupando a placa de vídeo).
- A saída do motor vai para pcs/<id>/logs/motor.log (para diagnóstico).

O carregamento roda numa thread: o banner e o chat abrem sem esperar.
"""
from __future__ import annotations

import os
import secrets
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .llm import ClienteLLM, ErroLLM

TEMPO_MAXIMO_CARREGAMENTO = 600     # modelos grandes num HD USB lento
MINIMO_TOKENS_POR_SEGUNDO = 2.0
PERFIL_MOTOR = 2          # muda quando os parâmetros do motor mudam (para medir a velocidade de novo)
BACKENDS = {"cuda": "--usecuda", "sem_cuda": "--usevulkan", "pc_antigo": None}


@dataclass
class EstadoMotor:
    situacao: str = "parado"        # parado | carregando | pronto | falhou
    detalhe: str = ""
    inicio: float = 0.0
    tokens_por_segundo: float | None = None
    eventos: list[str] = field(default_factory=list)


def nova_chave() -> str:
    """Chave secreta do motor. Só letras e números: uma chave começando com "-" seria lida pelo
    KoboldCpp como outra opção da linha de comando, e o motor não ligaria (acontecia 1 vez em 64)."""
    return secrets.token_hex(24)


def porta_livre() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _system32() -> Path:
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    ctypes.WinDLL("kernel32").GetSystemDirectoryW(buf, 32768)
    return Path(buf.value)


class _JobWindows:
    """Job Object: quando o Nomad termina (de qualquer jeito), o motor termina junto."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes
        self._k = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k.CreateJobObjectW.restype = wintypes.HANDLE
        self._k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self._k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.handle = self._k.CreateJobObjectW(None, None)
        if not self.handle:
            raise OSError("CreateJobObject falhou")

        class LimiteBasico(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Contadores(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("a", "b", "c", "d", "e", "f")]

        class LimiteEstendido(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", LimiteBasico), ("IoInfo", Contadores),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        info = LimiteEstendido()
        info.BasicLimitInformation.LimitFlags = 0x2000          # KILL_ON_JOB_CLOSE
        if not self._k.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise OSError("SetInformationJobObject falhou")

    def colocar(self, processo: subprocess.Popen) -> None:
        self._k.AssignProcessToJobObject(self.handle, int(processo._handle))  # noqa: SLF001


class Motor:
    def __init__(self, raiz: Path, executavel: str, modelo: str, contexto: int, tipo_motor: str | None,
                 pasta_logs: Path, verificar_executavel: Callable[[str], bool] | None = None,
                 comando_teste: list[str] | None = None) -> None:
        self.raiz = Path(raiz)
        self.executavel = executavel           # relativo à raiz (ex.: motor/koboldcpp.exe)
        self.modelo = modelo                   # relativo à raiz
        self.contexto = contexto
        self.tipo_motor = tipo_motor
        self.pasta_logs = Path(pasta_logs)
        self._verificar = verificar_executavel
        self._comando_teste = comando_teste    # usado nos testes no lugar do KoboldCpp
        self.estado = EstadoMotor()
        self.cliente: ClienteLLM | None = None
        self._processo: subprocess.Popen | None = None
        self._job = None
        self._thread: threading.Thread | None = None
        self._log = None

    # ------------------------------------------------------------------
    def _comando(self, porta: int, chave: str) -> list[str]:
        if self._comando_teste is not None:
            return [*self._comando_teste, "--port", str(porta), "--password", chave]
        cmd = [str(self.raiz / self.executavel), "--model", str(self.raiz / self.modelo),
               "--host", "127.0.0.1", "--port", str(porta), "--password", chave,
               "--contextsize", str(self.contexto), "--gpulayers", "-1", "--jinja", "--quiet"]
        backend = BACKENDS.get(self.tipo_motor or "")
        if backend:
            cmd.append(backend)
        if self.tipo_motor == "cuda":
            # Flash attention + memória da conversa em 8 bits: sobra mais VRAM para o modelo (mais rápido).
            cmd += ["--flashattention", "--quantkv", "1"]
        return cmd

    def iniciar(self) -> None:
        """Começa a carregar em segundo plano."""
        if self.estado.situacao in ("carregando", "pronto"):
            return
        self.estado = EstadoMotor("carregando", "ligando o motor", time.monotonic())
        self._thread = threading.Thread(target=self._carregar, name="nomad-motor", daemon=True)
        self._thread.start()

    def _falhar(self, detalhe: str) -> None:
        self.estado.situacao, self.estado.detalhe = "falhou", detalhe
        self._encerrar_processo()

    def _carregar(self) -> None:
        try:
            if self._comando_teste is None:
                if not (self.raiz / self.executavel).is_file() or not (self.raiz / self.modelo).is_file():
                    return self._falhar("motor ou modelo não encontrado no HD")
                if self._verificar and not self._verificar(self.executavel):
                    return self._falhar("o executável do motor não confere com o manifesto (alterado?)")
            porta, chave = porta_livre(), nova_chave()
            self.pasta_logs.mkdir(parents=True, exist_ok=True)
            self._log = open(self.pasta_logs / "motor.log", "ab")
            ambiente = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
            opcoes: dict = {}
            if os.name == "nt":
                opcoes["creationflags"] = 0x08000000 | 0x00000200   # sem janela + grupo próprio (Ctrl+C não chega)
                try:
                    self._job = _JobWindows()
                except OSError:
                    self._job = None
            self._processo = subprocess.Popen(self._comando(porta, chave), cwd=str(self.raiz / "motor")
                                              if (self.raiz / "motor").is_dir() else None,
                                              stdin=subprocess.DEVNULL, stdout=self._log, stderr=subprocess.STDOUT,
                                              env=ambiente, **opcoes)
            if self._job is not None:
                try:
                    self._job.colocar(self._processo)
                except OSError:
                    pass
            self.cliente = ClienteLLM(porta, chave)
            self.estado.detalhe = "carregando o modelo"
            limite = time.monotonic() + TEMPO_MAXIMO_CARREGAMENTO
            while time.monotonic() < limite:
                if self._processo.poll() is not None:
                    return self._falhar(f"o motor fechou sozinho (código {self._processo.returncode}); "
                                        "veja pcs/<id>/logs/motor.log")
                if self.cliente.pronto():
                    self.estado.situacao, self.estado.detalhe = "pronto", "pronto"
                    return
                time.sleep(0.5)
            return self._falhar("o modelo demorou demais para carregar")
        except Exception as e:  # noqa: BLE001 — nada pode derrubar o Nomad
            return self._falhar(f"erro ao ligar o motor: {type(e).__name__}: {e}")

    def esperar(self, tempo: float | None = None) -> str:
        if self._thread is not None:
            self._thread.join(tempo)
        return self.estado.situacao

    def medir_velocidade(self) -> float | None:
        """Tokens por segundo numa resposta curta (guardado no desempenho.json)."""
        if self.estado.situacao != "pronto" or self.cliente is None:
            return None
        try:
            r = self.cliente.conversar([{"role": "user", "content": "Conte de 1 a 30, separado por vírgulas."}],
                                       max_tokens=96)
        except ErroLLM:
            return None
        tokens = r.tokens_gerados or max(1, round(len(r.texto + r.pensamento) / 3.5))   # estimativa se o motor não informar
        if r.segundos <= 0:
            return None
        self.estado.tokens_por_segundo = round(tokens / r.segundos, 1)
        return self.estado.tokens_por_segundo

    def _encerrar_processo(self) -> None:
        p = self._processo
        if p is not None and p.poll() is None:
            try:
                if os.name == "nt":
                    # /T: encerra também os processos filhos (o KoboldCpp é um executável que abre outro).
                    subprocess.run([str(_system32() / "taskkill.exe"), "/PID", str(p.pid), "/T", "/F"],
                                   capture_output=True, timeout=15)
                else:
                    p.terminate()
                p.wait(10)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    p.kill()
                except OSError:
                    pass
        if self._log is not None:
            try:
                self._log.close()
            except OSError:
                pass
            self._log = None

    def parar(self) -> None:
        self._encerrar_processo()
        if self.estado.situacao != "falhou":
            self.estado.situacao, self.estado.detalhe = "parado", "desligado"
