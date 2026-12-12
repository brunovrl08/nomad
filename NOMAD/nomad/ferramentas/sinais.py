"""
Sinais de comportamento suspeito em processos (regras em código, sem IA).

Cada sinal é um FATO observado ("sem assinatura rodando do AppData",
"conectado à porta 3333"), nunca uma conclusão. Nenhum sinal, sozinho ou
somado, "confirma" uma ameaça: isso exige antivírus, VirusTotal, YARA ou
análise de código (etapas 10 e 11). A nota de 0 a 100 chega na Etapa 8;
aqui os sinais só são classificados como FORTES ou FRACOS.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .coleta import Amostra, Processo

# Nomes de processos do Windows (usados para achar disfarces).
NOMES_DO_WINDOWS = frozenset({
    "svchost.exe", "csrss.exe", "lsass.exe", "winlogon.exe", "services.exe", "smss.exe", "explorer.exe",
    "wininit.exe", "spoolsv.exe", "taskhostw.exe", "dwm.exe", "conhost.exe", "rundll32.exe", "dllhost.exe",
    "ctfmon.exe", "sihost.exe", "searchindexer.exe", "runtimebroker.exe", "msmpeng.exe", "audiodg.exe",
    "fontdrvhost.exe", "wmiprvse.exe", "taskmgr.exe", "regsvr32.exe", "searchhost.exe", "lsm.exe",
    "system", "registry", "smartscreen.exe", "securityhealthservice.exe", "wuauclt.exe", "taskeng.exe",
})
# Programas legítimos com nome parecido com o de um processo do Windows (não são disfarce).
NOMES_LEGITIMOS_PARECIDOS = frozenset({
    "iexplore.exe", "taskhost.exe", "searchapp.exe", "searchui.exe", "searchprotocolhost.exe",
    "searchfilterhost.exe", "lsaiso.exe", "wmiapsrv.exe", "dashost.exe", "svchost.exe", "taskhostex.exe",
    "sppsvc.exe", "smss.exe", "msmpeng.exe", "nissrv.exe", "mpcmdrun.exe", "lsm.exe", "conhost.exe",
})
# Estes nomes também existem legitimamente fora da pasta do Windows (não acusar "fora do lugar").
_NOMES_QUE_PODEM_ESTAR_FORA = frozenset({"msmpeng.exe", "securityhealthservice.exe", "system", "registry"})

MINERADORES_CONHECIDOS = frozenset({
    "xmrig", "xmr-stak", "xmrstak", "nbminer", "t-rex", "trex", "phoenixminer", "lolminer", "gminer",
    "teamredminer", "nanominer", "ccminer", "cpuminer", "cpuminer-opt", "ethminer", "minerd", "bminer",
    "srbminer", "srbminer-multi", "wildrig", "excavator", "claymore", "nheqminer", "kawpowminer", "rigel",
    "bzminer", "onezerominer", "xmrig-cuda", "minergate",
})
PORTAS_MINERACAO = frozenset({3333, 3334, 3335, 4444, 5555, 6666, 7777, 9999, 14433, 14444, 45560, 45700})
_MINERACAO_CMD = re.compile(
    r"stratum\d?\+(tcp|ssl|tls)|--donate-level|--coin[ =]|--algo[ =]|--cpu-max-threads|--randomx"
    r"|nanopool|2miners|f2pool|ethermine|supportxmr|moneroocean|hashvault|minexmr|nicehash|unmineable"
    r"|herominers|c3pool|xmrpool|-a\s+(rx/0|ethash|kawpow|cryptonight|autolykos)", re.IGNORECASE)

HOSPEDEIROS_DE_SCRIPT = frozenset({"powershell.exe", "pwsh.exe", "cmd.exe", "wscript.exe", "cscript.exe",
                                   "mshta.exe", "rundll32.exe", "regsvr32.exe", "certutil.exe", "bitsadmin.exe"})
PROGRAMAS_OFFICE = frozenset({"winword.exe", "excel.exe", "powerpnt.exe", "outlook.exe", "msaccess.exe",
                              "mspub.exe", "onenote.exe"})
_CMD_OFUSCADO = re.compile(
    r"(?:^|\s)-(?:e|en|enc|enco|encod|encode|encoded|encodedc\w*)\s+[A-Za-z0-9+/=]{20,}|frombase64string|"
    r"downloadstring|downloadfile|invoke-expression|\biex\b|-w(?:indowstyle)?\s+hidden|"
    r"net\.webclient|invoke-webrequest|bitstransfer|-urlcache\s+-split", re.IGNORECASE)
_APAGA_COPIAS = re.compile(
    r"vssadmin(\.exe)?\s+(delete\s+shadows|resize\s+shadowstorage)|shadowcopy\s+delete|"
    r"bcdedit(\.exe)?\s+/set\s+.*recoveryenabled\s+no|wbadmin(\.exe)?\s+delete\s+(catalog|systemstatebackup)|"
    r"win32_shadowcopy.*delete", re.IGNORECASE)
_PASTAS_DE_USUARIO = ("\\appdata\\", "\\temp\\", "\\users\\public\\", "\\$recycle.bin\\", "\\programdata\\",
                      "\\downloads\\")

CPU_ALTO = 50.0            # % da máquina inteira
GPU_ALTO = 60.0            # %
OCIOSO_S = 120.0           # sem mexer no mouse/teclado há 2 min
ESCRITA_ALTA = 20 * 1024 * 1024   # 20 MB/s


@dataclass(frozen=True)
class Sinal:
    codigo: str
    texto: str
    forte: bool


def _normalizar_nome(nome: str) -> str:
    return nome.casefold().translate(str.maketrans("0135|", "oiesl")).replace("rn", "m").replace("vv", "w")


def _distancia(a: str, b: str, limite: int = 2) -> int:
    """Distância de edição (com limite, para ser rápida)."""
    if abs(len(a) - len(b)) > limite:
        return limite + 1
    anterior = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        atual = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            atual[j] = min(anterior[j] + 1, atual[j - 1] + 1, anterior[j - 1] + (ca != cb))
        if min(atual) > limite:
            return limite + 1
        anterior = atual
    return anterior[-1]


def _letras_trocadas(a: str, b: str) -> bool:
    """Duas letras vizinhas trocadas de lugar (scvhost ↔ svchost)."""
    if len(a) != len(b) or len(a) < 5:
        return False
    dif = [i for i in range(len(a)) if a[i] != b[i]]
    return len(dif) == 2 and dif[1] == dif[0] + 1 and a[dif[0]] == b[dif[1]] and a[dif[1]] == b[dif[0]]


def nome_imitado(nome: str) -> str | None:
    """Se o nome imita um processo do Windows (svch0st.exe, scvhost.exe...), devolve o original."""
    n = nome.casefold()
    if n in NOMES_DO_WINDOWS or not n.endswith(".exe"):
        return None
    if n in NOMES_LEGITIMOS_PARECIDOS:
        return None
    norm = _normalizar_nome(n)
    for original in NOMES_DO_WINDOWS:
        if not original.endswith(".exe"):
            continue
        orig_norm = _normalizar_nome(original)
        if norm == orig_norm:
            return original
        base_o, base_n = orig_norm[:-4], norm[:-4]
        if _letras_trocadas(base_n, base_o):
            return original
        if len(base_o) >= 5 and _distancia(base_n, base_o, 2 if len(base_o) >= 8 else 1) <= (2 if len(base_o) >= 8 else 1):
            return original
    return None


def _dentro(caminho: str, pasta: str) -> bool:
    if not caminho or not pasta:
        return False
    return caminho.casefold().replace("/", "\\").startswith(pasta.casefold().rstrip("\\/") + "\\")


def sinais_do_processo(p: Processo, amostra: Amostra, pasta_windows: str) -> list[Sinal]:
    if p.do_nomad:
        return []                     # o próprio Nomad e o motor de IA dele
    s: list[Sinal] = []
    nome = p.nome.casefold()
    exe_cf = (p.exe or "").casefold().replace("/", "\\")
    cmd = p.linha_de_comando
    ass = p.assinatura

    # --- assinatura e local -----------------------------------------------------
    if ass.status == "invalida":
        s.append(Sinal("assinatura_invalida", "assinatura digital inválida ou adulterada", True))
    elif ass.status == "sem_assinatura":
        if any(x in exe_cf for x in _PASTAS_DE_USUARIO):
            s.append(Sinal("sem_assinatura_pasta_usuario",
                           "sem assinatura digital, rodando de pasta temporária/AppData/Downloads", True))
        else:
            s.append(Sinal("sem_assinatura", "sem assinatura digital", False))

    # --- disfarces ----------------------------------------------------------------
    if nome in NOMES_DO_WINDOWS and nome not in _NOMES_QUE_PODEM_ESTAR_FORA and p.exe and pasta_windows \
            and not _dentro(p.exe, pasta_windows):
        s.append(Sinal("nome_do_windows_fora_do_lugar",
                       f"usa o nome de um processo do Windows ({p.nome}), mas roda fora da pasta do Windows", True))
    imitado = nome_imitado(p.nome)
    if imitado:
        s.append(Sinal("nome_imitando", f"nome parecido com o do processo do Windows {imitado} (possível disfarce)",
                       True))

    # --- mineração ----------------------------------------------------------------
    base = nome[:-4] if nome.endswith(".exe") else nome
    if base in MINERADORES_CONHECIDOS:
        s.append(Sinal("minerador_conhecido", f"nome de um programa de mineração conhecido ({p.nome})", True))
    if cmd and _MINERACAO_CMD.search(cmd):
        s.append(Sinal("comando_de_mineracao", "linha de comando com parâmetros de mineração de criptomoeda", True))
    portas = sorted({c.remoto_porta for c in p.conexoes
                     if c.remoto_porta in PORTAS_MINERACAO and c.estado in ("ESTABLISHED", "SYN_SENT")})
    if portas:
        s.append(Sinal("porta_mineracao",
                       "conectado a porta comum de pool de mineração (" + ", ".join(map(str, portas)) + ")", True))

    # --- uso de recursos ----------------------------------------------------------
    ocioso = amostra.ocioso_s is not None and amostra.ocioso_s >= OCIOSO_S
    if p.cpu >= CPU_ALTO:
        s.append(Sinal("cpu_alta_ocioso" if ocioso else "cpu_alta",
                       f"usando {p.cpu:.0f}% do processador" + (" com o PC parado" if ocioso else ""), False))
    if p.gpu is not None and p.gpu >= GPU_ALTO:
        s.append(Sinal("gpu_alta_ocioso" if ocioso else "gpu_alta",
                       f"usando {p.gpu:.0f}% da placa de vídeo" + (" com o PC parado" if ocioso else ""), False))
    if p.escrita_bps is not None and p.escrita_bps >= ESCRITA_ALTA:
        s.append(Sinal("escrita_alta", f"gravando {p.escrita_bps / (1024 * 1024):.0f} MB/s no disco", False))

    # --- comportamento de ataque --------------------------------------------------
    if cmd and nome in HOSPEDEIROS_DE_SCRIPT and _CMD_OFUSCADO.search(cmd):
        s.append(Sinal("comando_ofuscado", "linha de comando escondida, codificada ou que baixa algo da internet",
                       True))
    pai = amostra.por_pid().get(p.ppid) if p.ppid is not None else None
    if pai is not None and pai.nome.casefold() in PROGRAMAS_OFFICE and nome in HOSPEDEIROS_DE_SCRIPT:
        s.append(Sinal("aberto_pelo_office", f"aberto pelo {pai.nome} (macro de documento abrindo {p.nome})", True))
    if cmd and _APAGA_COPIAS.search(cmd):
        s.append(Sinal("apaga_copias_de_seguranca",
                       "comando que apaga as cópias de segurança do Windows (típico de ransomware)", True))

    # Programas assinados pela Microsoft: sinais fracos de uso não dizem nada.
    if ass.microsoft:
        s = [x for x in s if x.forte or x.codigo.endswith("_ocioso")]
    return s


def classificar(sinais: list[Sinal]) -> str | None:
    """'suspeito' (algum sinal forte ou 3+ sinais), 'atencao' (2 sinais fracos) ou None."""
    if any(x.forte for x in sinais) or len(sinais) >= 3:
        return "suspeito"
    if len(sinais) >= 2:
        return "atencao"
    return None
