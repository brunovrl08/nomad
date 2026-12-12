"""
Escolha da versão do Nomad: NORMAL, LITE ou EMERGÊNCIA (sem IA).

Entradas:
- o hardware do PC (compatibilidade.json, gerado pelo verificar_pc.bat);
- os limites e modelos de nomad/modelos.json (assinado pelo manifesto);
- a versão forçada pelo usuário com /versao (pcs/<id>/preferencias.json).

Regras (iguais às do verificar_pc.bat):
- NORMAL: VRAM >= 6 GB ou RAM >= 16 GB.
- LITE: abaixo disso, mas RAM >= 8 GB.
- EMERGÊNCIA: RAM < 8 GB, processador sem AVX, motor ou modelo ausente.
- Sem AVX2: usa o motor "pc_antigo" e rebaixa NORMAL para LITE.
- RAM não detectada: recomenda LITE (a mais segura).

Se a versão escolhida não tiver modelo no HD, o Nomad desce de versão em vez
de travar. Segurança (porteiro, quarentena, logs...) é idêntica nas três.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from . import preferencias

VERSOES = ("normal", "lite", "emergencia")
NOMES = {"normal": "NORMAL", "lite": "LITE", "emergencia": "EMERGÊNCIA (sem IA)"}
TIPOS_MOTOR = ("cuda", "sem_cuda", "pc_antigo")
TOLERANCIA_RAM_GB = 0.5      # 16 GB instalados às vezes aparecem como 15,6 GB
TOLERANCIA_VRAM_GB = 0.25
PASTAS_PERMITIDAS = {"motor": ("motor",), "modelo": ("modelo",)}


class ErroConfig(Exception):
    """modelos.json inválido."""


# ---------------------------------------------------------------------------
# Configuração (modelos.json)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Limites:
    normal_vram_minima_gb: float = 6
    normal_ram_minima_gb: float = 16
    lite_ram_minima_gb: float = 8
    moe_ram_minima_gb: float = 32


@dataclass(frozen=True)
class Candidato:
    nome: str
    arquivo: str            # relativo à raiz do Nomad, com "/"
    ram_minima_gb: float
    contexto: int


@dataclass(frozen=True)
class ConfigModelos:
    limites: Limites
    motores: Mapping[str, str]
    geral: Mapping[str, tuple[Candidato, ...]]     # versão → candidatos
    codigo: Mapping[str, tuple[Candidato, ...]]


def _numero(v: object, nome: str, minimo: float, maximo: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not minimo <= v <= maximo:
        raise ErroConfig(f"{nome} precisa ser um número de {minimo:g} a {maximo:g}")
    return float(v)


def _caminho_relativo(v: object, nome: str, pasta: str) -> str:
    if not isinstance(v, str) or not v or len(v) > 300:
        raise ErroConfig(f"{nome}: caminho inválido")
    partes = v.split("/")
    if ("\\" in v or ":" in v or v.startswith("/") or any(p in ("", ".", "..") for p in partes)
            or partes[0] != pasta or len(partes) < 2):
        raise ErroConfig(f"{nome}: o caminho precisa estar dentro de {pasta}/ (use '/' e sem '..')")
    return v


def _sem_comentarios(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}


def config_de_dict(dados: object) -> ConfigModelos:
    if not isinstance(dados, dict) or dados.get("versao") != 1:
        raise ErroConfig("modelos.json precisa ser um objeto com \"versao\": 1")
    lim = dados.get("limites")
    if not isinstance(lim, dict):
        raise ErroConfig("'limites' ausente")
    lim = _sem_comentarios(lim)
    esperados = {f for f in Limites.__dataclass_fields__}
    if set(lim) != esperados:
        raise ErroConfig(f"'limites' precisa ter exatamente: {', '.join(sorted(esperados))}")
    limites = Limites(**{k: _numero(v, k, 1, 1024) for k, v in lim.items()})
    if limites.lite_ram_minima_gb > limites.normal_ram_minima_gb:
        raise ErroConfig("lite_ram_minima_gb não pode ser maior que normal_ram_minima_gb")

    mot = dados.get("motores")
    if not isinstance(mot, dict) or set(_sem_comentarios(mot)) != set(TIPOS_MOTOR):
        raise ErroConfig(f"'motores' precisa ter: {', '.join(TIPOS_MOTOR)}")
    motores = {k: _caminho_relativo(v, f"motores.{k}", "motor") for k, v in _sem_comentarios(mot).items()}

    vers = dados.get("versoes")
    if not isinstance(vers, dict) or set(_sem_comentarios(vers)) != {"normal", "lite"}:
        raise ErroConfig("'versoes' precisa ter 'normal' e 'lite'")
    geral: dict[str, tuple[Candidato, ...]] = {}
    codigo: dict[str, tuple[Candidato, ...]] = {}
    for versao in ("normal", "lite"):
        bloco = vers[versao]
        if not isinstance(bloco, dict) or set(_sem_comentarios(bloco)) != {"geral", "codigo"}:
            raise ErroConfig(f"versoes.{versao} precisa ter 'geral' e 'codigo'")
        for tipo, destino in (("geral", geral), ("codigo", codigo)):
            lista = bloco[tipo]
            if not isinstance(lista, list) or len(lista) > 20 or (tipo == "geral" and not lista):
                raise ErroConfig(f"versoes.{versao}.{tipo} precisa ser uma lista" +
                                 (" com pelo menos um modelo" if tipo == "geral" else ""))
            cands = []
            for i, c in enumerate(lista):
                ref = f"versoes.{versao}.{tipo}[{i}]"
                if not isinstance(c, dict) or set(c) != {"nome", "arquivo", "ram_minima_gb", "contexto"}:
                    raise ErroConfig(f"{ref} precisa ter nome, arquivo, ram_minima_gb e contexto")
                if not isinstance(c["nome"], str) or not 0 < len(c["nome"]) <= 80:
                    raise ErroConfig(f"{ref}.nome inválido")
                arq = _caminho_relativo(c["arquivo"], f"{ref}.arquivo", "modelo")
                if not arq.lower().endswith(".gguf"):
                    raise ErroConfig(f"{ref}.arquivo precisa ser um .gguf")
                ctx = c["contexto"]
                if isinstance(ctx, bool) or not isinstance(ctx, int) or not 512 <= ctx <= 1_048_576:
                    raise ErroConfig(f"{ref}.contexto precisa ser um inteiro de 512 a 1048576")
                cands.append(Candidato(c["nome"], arq, _numero(c["ram_minima_gb"], f"{ref}.ram_minima_gb", 0, 1024),
                                       ctx))
            destino[versao] = tuple(cands)
    return ConfigModelos(limites, motores, geral, codigo)


def carregar_config(raiz: Path) -> ConfigModelos:
    caminho = Path(raiz) / "nomad" / "modelos.json"
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ErroConfig("nomad/modelos.json não encontrado") from None
    except (OSError, ValueError) as e:
        raise ErroConfig(f"nomad/modelos.json ilegível: {e}") from None
    return config_de_dict(dados)


# ---------------------------------------------------------------------------
# Hardware e recomendação
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Hardware:
    """Dados do PC. None = não detectado."""

    windows_compativel: bool | None = None
    ram_total_gb: float | None = None
    ram_livre_gb: float | None = None
    vram_gb: float | None = None
    gpu_nome: str | None = None          # GPU dedicada com mais VRAM
    nvidia: bool = False                 # existe GPU NVIDIA dedicada
    avx: bool | None = None
    avx2: bool | None = None


@dataclass(frozen=True)
class Recomendacao:
    versao: str
    motivos: tuple[str, ...]
    motor_tipo: str | None
    aguenta_moe: bool
    alertas: tuple[str, ...] = ()


def _gb(v: float) -> str:
    return f"{v:.0f}" if abs(v - round(v)) < 0.05 else f"{v:.1f}".replace(".", ",")


def recomendar(hw: Hardware, lim: Limites) -> Recomendacao:
    motivos: list[str] = []
    alertas: list[str] = []
    ram, vram = hw.ram_total_gb, hw.vram_gb or 0.0
    vram_ok = vram >= lim.normal_vram_minima_gb - TOLERANCIA_VRAM_GB
    ram_normal = ram is not None and ram >= lim.normal_ram_minima_gb - TOLERANCIA_RAM_GB

    if hw.windows_compativel is False:
        return Recomendacao("emergencia", ("Windows incompatível (o Nomad exige Windows 10/11 de 64 bits)",),
                            None, False)
    if ram is None and not vram_ok:
        versao = "lite"
        motivos.append("RAM não detectada: recomendando a versão mais segura")
    elif vram_ok or ram_normal:
        versao = "normal"
        partes = []
        if vram_ok:
            partes.append(f"{hw.gpu_nome or 'placa de vídeo'} com {_gb(vram)} GB")
        if ram is not None:
            partes.append(f"{_gb(ram)} GB de RAM")
        motivos.append(" + ".join(partes))
    elif ram >= lim.lite_ram_minima_gb - TOLERANCIA_RAM_GB:
        versao = "lite"
        motivos.append(f"{_gb(ram)} GB de RAM e sem placa de vídeo com {_gb(lim.normal_vram_minima_gb)} GB")
    else:
        versao = "emergencia"
        motivos.append(f"só {_gb(ram)} GB de RAM (a IA precisa de pelo menos {_gb(lim.lite_ram_minima_gb)} GB)")

    # Motor: depende do processador (AVX/AVX2) e da placa de vídeo.
    if hw.avx2 is True:
        motor: str | None = "cuda" if hw.nvidia else "sem_cuda"
    elif hw.avx is False and hw.avx2 is False:
        motor = None
    else:
        motor = "pc_antigo"

    if motor is None:
        if versao != "emergencia":
            motivos.append("processador sem AVX: nenhum motor de IA funciona nele")
        versao = "emergencia"
    elif hw.avx2 is not True and versao == "normal":
        versao = "lite"
        motivos.append("processador sem AVX2" if hw.avx2 is False else "AVX2 não detectado")

    if hw.ram_livre_gb is not None and versao != "emergencia" and hw.ram_livre_gb < 4:
        alertas.append(f"pouca RAM livre agora ({_gb(hw.ram_livre_gb)} GB): feche programas antes de usar a IA")
    moe = ram is not None and ram >= lim.moe_ram_minima_gb - TOLERANCIA_RAM_GB
    return Recomendacao(versao, tuple(motivos), motor, moe, tuple(alertas))


# ---------------------------------------------------------------------------
# Escolha final (com o que realmente existe no HD)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Escolha:
    versao: str
    motivos: tuple[str, ...]
    recomendacao: Recomendacao
    forcada: str | None = None
    motor: str | None = None                 # caminho relativo do executável
    modelo_geral: Candidato | None = None
    modelo_codigo: Candidato | None = None   # pode ser o mesmo do geral
    avisos: tuple[str, ...] = field(default_factory=tuple)

    @property
    def nome(self) -> str:
        return NOMES[self.versao]


def _existe(raiz: Path, rel: str) -> bool:
    p = Path(raiz) / rel
    return p.is_file() and not p.is_symlink()


def _primeiro(raiz: Path, cands: tuple[Candidato, ...], ram: float | None) -> Candidato | None:
    for c in cands:
        cabe = c.ram_minima_gb == 0 or (ram is not None and ram >= c.ram_minima_gb - TOLERANCIA_RAM_GB)
        if cabe and _existe(raiz, c.arquivo):
            return c
    return None


def escolher(raiz: Path, hw: Hardware, config: ConfigModelos, forcada: str | None = None) -> Escolha:
    rec = recomendar(hw, config.limites)
    avisos: list[str] = list(rec.alertas)
    motivos = list(rec.motivos)
    alvo = rec.versao
    if forcada in VERSOES:
        alvo = forcada
        if forcada != rec.versao:
            from .idioma import T
            motivos = [T(f"definida pela edição escolhida (recomendada para este PC: {NOMES[rec.versao]})",
                         f"set by the chosen edition (recommended for this PC: {NOMES[rec.versao]})")]
        if VERSOES.index(forcada) < VERSOES.index(rec.versao):
            avisos.append("a versão forçada está acima da recomendada para este PC: pode ficar lenta ou falhar")

    if alvo == "emergencia":
        return Escolha("emergencia", tuple(motivos), rec, forcada, avisos=tuple(avisos))

    motor = config.motores.get(rec.motor_tipo or "")
    if motor is None or not _existe(raiz, motor):
        avisos.append(f"motor de IA não encontrado ({motor or 'nenhum compatível'}): usando o Modo de Emergência")
        return Escolha("emergencia", tuple(motivos), rec, forcada, avisos=tuple(avisos))

    for versao in VERSOES[VERSOES.index(alvo):]:
        if versao == "emergencia":
            avisos.append("nenhum modelo de IA encontrado no HD: usando o Modo de Emergência")
            return Escolha("emergencia", tuple(motivos), rec, forcada, avisos=tuple(avisos))
        geral = _primeiro(raiz, config.geral[versao], hw.ram_total_gb)
        if geral is None:
            pasta = config.geral[versao][0].arquivo.rsplit("/", 1)[0]
            avisos.append(f"nenhum modelo da versão {NOMES[versao]} em {pasta}/: descendo uma versão")
            continue
        codigo = _primeiro(raiz, config.codigo[versao], hw.ram_total_gb) or geral
        return Escolha(versao, tuple(motivos), rec, forcada, motor, geral, codigo, tuple(avisos))
    raise AssertionError("inalcançável")  # pragma: no cover


def versao_abaixo(versao: str) -> str | None:
    """Para descer de versão quando o modelo falhar ou ficar lento demais (usado na Etapa 5)."""
    i = VERSOES.index(versao)
    return VERSOES[i + 1] if i + 1 < len(VERSOES) else None


# ---------------------------------------------------------------------------
# Versão forçada (/versao), guardada por PC
# ---------------------------------------------------------------------------
def ler_versao_forcada(pasta_pc: Path) -> str | None:
    return preferencias.ler(pasta_pc, "versao_forcada")


def gravar_versao_forcada(pasta_pc: Path, versao: str | None) -> None:
    """versao=None (ou 'auto') volta para a escolha automática."""
    if versao not in (None, "auto") and versao not in VERSOES:
        raise ValueError(f"versão inválida: {versao}")
    preferencias.gravar(pasta_pc, "versao_forcada", None if versao in (None, "auto") else versao)
