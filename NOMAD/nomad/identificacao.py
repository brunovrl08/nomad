"""
Identificação do PC: um ID único e estável para cada computador.

O ID separa os dados de cada PC em pcs/<id>/ (logs, relatórios, foto do
sistema, desempenho). Ele vem do MachineGuid do Windows, que é criado na
instalação do Windows e não muda com o uso. O valor bruto NÃO é gravado:
guardamos só um resumo (hash), para não espalhar um identificador da máquina.

Se o Windows for reinstalado, o PC ganha um ID novo, o que faz sentido:
é um sistema novo, com outra "foto".

pcs/ pode ser gravado por qualquer programa do PC. Por isso tudo que é lido
de lá é tratado como dado não confiável, e o Nomad se recusa a usar uma pasta
de PC que tenha sido trocada por um link (um vírus poderia apontá-la para a
pasta de inicialização do Windows, por exemplo).
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

_ID_VALIDO = re.compile(r"^pc-[0-9a-f]{16}$")
_GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
TAMANHO_MAXIMO_INFO = 64 * 1024


class ErroIdentificacao(Exception):
    pass


@dataclass(frozen=True)
class InfoPC:
    id: str
    nome: str
    pasta: Path
    primeira_vez: bool
    origem: str          # "machine_guid" (estável) ou "alternativo" (menos estável)


def ler_machine_guid() -> str | None:
    if os.name != "nt":
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as chave:
            valor, _ = winreg.QueryValueEx(chave, "MachineGuid")
    except OSError:
        return None
    if isinstance(valor, str) and _GUID.match(valor.strip().lower()):
        return valor.strip().lower()
    return None


def _base_alternativa() -> str:
    """Nome do computador + número de série do disco do Windows (usado só se não houver MachineGuid).

    Precisa dar o MESMO resultado que o verificar_pc.bat calcula
    ($env:COMPUTERNAME minúsculo + '|' + VolumeSerialNumber minúsculo).
    """
    nome, serial = platform.node().lower(), ""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        buf_nome = ctypes.create_unicode_buffer(64)
        tamanho = wintypes.DWORD(64)
        if k.GetComputerNameW(buf_nome, ctypes.byref(tamanho)):
            nome = buf_nome.value.lower()
        buf = ctypes.create_unicode_buffer(260)
        k.GetSystemWindowsDirectoryW(buf, 260)
        numero = wintypes.DWORD()
        if k.GetVolumeInformationW(buf.value[:3], None, 0, ctypes.byref(numero), None, None, None, 0):
            serial = f"{numero.value:08x}"
    return f"{nome}|{serial}"


def calcular_id(base: str) -> str:
    return "pc-" + hashlib.sha256(("nomad-id-do-pc:" + base).encode("utf-8")).hexdigest()[:16]


def nome_do_computador() -> str:
    nome = platform.node() or "desconhecido"
    nome = "".join(c for c in nome if c.isprintable())[:64]
    return nome or "desconhecido"


def _eh_link(p: Path) -> bool:
    return p.is_symlink() or bool(getattr(os.path, "isjunction", lambda _x: False)(p))


def _pasta_real(p: Path) -> None:
    """Cria a pasta se preciso e garante que ela não é um link."""
    if _eh_link(p):
        raise ErroIdentificacao(f"a pasta {p} foi trocada por um link (possível ataque); o Nomad não vai usá-la")
    if p.exists() and not p.is_dir():
        raise ErroIdentificacao(f"{p} deveria ser uma pasta")
    p.mkdir(exist_ok=True)


def _ler_info(caminho: Path) -> dict:
    try:
        if _eh_link(caminho) or caminho.stat().st_size > TAMANHO_MAXIMO_INFO:
            return {}
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


def _gravar_json(caminho: Path, dados: dict) -> None:
    temporario = caminho.with_name(caminho.name + ".tmp")
    temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporario, caminho)


def identificar_pc(pasta_pcs: Path, base_id: str | None = None) -> InfoPC:
    """Descobre o ID deste PC e prepara pcs/<id>/ (logs/ e relatorios/)."""
    if base_id is None:
        guid = ler_machine_guid()
        base, origem = (guid, "machine_guid") if guid else (_base_alternativa(), "alternativo")
    else:
        base, origem = base_id, "machine_guid"
    id_pc = calcular_id(base)
    if not _ID_VALIDO.match(id_pc):          # nunca deveria acontecer; protege o nome da pasta
        raise ErroIdentificacao("ID do PC inválido")

    pasta_pcs = Path(pasta_pcs)
    _pasta_real(pasta_pcs)
    pasta = pasta_pcs / id_pc
    _pasta_real(pasta)
    for sub in ("logs", "relatorios"):
        _pasta_real(pasta / sub)

    caminho_info = pasta / "info.json"
    info = _ler_info(caminho_info)
    primeira_vez = not info
    agora = datetime.now().astimezone().isoformat(timespec="seconds")
    nome = nome_do_computador()
    novo = {
        "id": id_pc,
        "nome_do_computador": nome,
        "sistema": f"{platform.system()} {platform.release()} ({platform.version()})",
        "origem_do_id": origem,
        "primeira_vez": info.get("primeira_vez") if isinstance(info.get("primeira_vez"), str) else agora,
        "ultima_vez": agora,
    }
    try:
        _gravar_json(caminho_info, novo)
    except OSError as e:
        raise ErroIdentificacao(f"não foi possível gravar os dados do PC: {e}") from None
    return InfoPC(id_pc, nome, pasta, primeira_vez, origem)
