"""
Lixeira: "apagar" no Nomad é SEMPRE mandar para a Lixeira (nunca apagar de vez).

- Windows: SHFileOperationW com FOF_ALLOWUNDO (vai para a Lixeira) e
  FOF_WANTNUKEWARNING (se o Windows fosse apagar DE VEZ, por exemplo num
  pendrive sem Lixeira ou num arquivo grande demais para ela, ele pergunta
  antes em vez de apagar calado).
- Restaurar (para o /desfazer): lê os arquivos $I da pasta $Recycle.Bin da
  unidade (onde o Windows guarda o caminho original) e devolve o $R
  correspondente para o lugar. Só Python: nada de PowerShell.
- Fora do Windows (testes): LixeiraPasta, que move para uma pasta comum.
"""
from __future__ import annotations

import json
import os
import shutil
import struct
import time
import uuid
from pathlib import Path


class ErroLixeira(Exception):
    pass


class Lixeira:
    def enviar(self, caminho: str) -> float:
        """Manda para a Lixeira. Devolve o momento do envio (para achar o item ao restaurar)."""
        raise NotImplementedError

    def restaurar(self, caminho_original: str, depois_de: float) -> None:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------
_FO_DELETE = 3
_FOF_SILENT = 0x0004
_FOF_NOCONFIRMATION = 0x0010
_FOF_ALLOWUNDO = 0x0040
_FOF_NOERRORUI = 0x0400
_FOF_WANTNUKEWARNING = 0x4000
_EPOCA_FILETIME = 116444736000000000            # 1601 → 1970, em intervalos de 100 ns


def _filetime_para_unix(ft: int) -> float:
    return (ft - _EPOCA_FILETIME) / 10_000_000


def ler_info_lixeira(dados: bytes) -> tuple[str, float] | None:
    """Arquivo $I da Lixeira → (caminho original, momento em que foi apagado). None se não reconhecer."""
    if len(dados) < 24:
        return None
    versao, _tamanho, ft = struct.unpack_from("<qqq", dados, 0)
    try:
        if versao == 2 and len(dados) >= 28:            # Windows 10/11
            n = struct.unpack_from("<i", dados, 24)[0]
            if not 0 < n <= 32768:
                return None
            caminho = dados[28:28 + n * 2].decode("utf-16-le")
        elif versao == 1:                                 # Vista a 8.1: 260 caracteres fixos
            caminho = dados[24:24 + 520].decode("utf-16-le")
        else:
            return None
    except UnicodeDecodeError:
        return None
    return caminho.split("\x00", 1)[0], _filetime_para_unix(ft)


class LixeiraWindows(Lixeira):
    def enviar(self, caminho: str) -> float:
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", ctypes.c_void_p),
                        ("pTo", ctypes.c_void_p), ("fFlags", ctypes.c_ushort),
                        ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                        ("lpszProgressTitle", wintypes.LPCWSTR)]

        if not os.path.lexists(caminho):
            raise ErroLixeira("não existe")
        momento = time.time()
        buf = ctypes.create_unicode_buffer(caminho + "\x00")           # termina com dois nulos
        op = SHFILEOPSTRUCTW(None, _FO_DELETE, ctypes.cast(buf, ctypes.c_void_p), None,
                             _FOF_ALLOWUNDO | _FOF_NOCONFIRMATION | _FOF_SILENT | _FOF_NOERRORUI
                             | _FOF_WANTNUKEWARNING, False, None, None)
        codigo = ctypes.WinDLL("shell32").SHFileOperationW(ctypes.byref(op))
        if codigo != 0 or op.fAnyOperationsAborted:
            raise ErroLixeira(f"o Windows não mandou para a Lixeira (código {codigo:#x})"
                              if codigo else "operação cancelada")
        if os.path.lexists(caminho):
            raise ErroLixeira("o arquivo continua no lugar (em uso?)")
        return momento

    @staticmethod
    def _pastas_da_lixeira(caminho_original: str) -> list[Path]:
        raiz = Path(os.path.splitdrive(caminho_original)[0] + "\\") / "$Recycle.Bin"
        try:
            return [p for p in raiz.iterdir() if p.is_dir()]
        except OSError:
            return []

    @staticmethod
    def _forma_longa(caminho: str) -> str:
        """Compara caminhos pela forma longa: o TEMP pode vir como C:\\Users\\MARIAS~1\\..., mas a
        Lixeira guarda C:\\Users\\Maria Souza\\... (nome 8.3 x nome longo)."""
        pasta, nome = os.path.split(caminho)
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(32768)
            if ctypes.WinDLL("kernel32").GetLongPathNameW(pasta, buf, 32768):
                pasta = buf.value
        except (OSError, AttributeError):
            pass
        return os.path.join(pasta, nome).casefold()

    def _procurar(self, caminho_original: str, depois_de: float) -> tuple[list[tuple[float, Path, Path]], int]:
        alvos = {caminho_original.casefold(), self._forma_longa(caminho_original)}
        candidatos: list[tuple[float, Path, Path]] = []
        vistos = 0
        for pasta in self._pastas_da_lixeira(caminho_original):
            try:
                infos = list(pasta.glob("$I*"))
            except OSError:
                continue
            for info in infos:
                try:
                    lido = ler_info_lixeira(info.read_bytes()[:70000])
                except OSError:
                    continue
                if not lido:
                    continue
                vistos += 1
                if lido[1] < depois_de - 120:
                    continue
                if lido[0].casefold() in alvos or self._forma_longa(lido[0]) in alvos:
                    dados = info.with_name("$R" + info.name[2:])
                    if dados.exists():
                        candidatos.append((lido[1], info, dados))
        return candidatos, vistos

    def restaurar(self, caminho_original: str, depois_de: float) -> None:
        if os.path.lexists(caminho_original):
            raise ErroLixeira("já existe algo no local original (o Nomad não sobrescreve)")
        candidatos, vistos = [], 0
        for tentativa in range(4):                 # o Windows às vezes demora um instante para gravar o $I
            candidatos, vistos = self._procurar(caminho_original, depois_de)
            if candidatos:
                break
            time.sleep(0.5)
        if not candidatos:
            raise ErroLixeira("o item não foi encontrado na Lixeira (já foi restaurado ou a Lixeira foi esvaziada; "
                              f"{vistos} item(ns) conferidos na Lixeira desta unidade)")
        _, info, dados = max(candidatos)
        Path(caminho_original).parent.mkdir(parents=True, exist_ok=True)
        os.rename(dados, caminho_original)
        try:
            info.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Pasta comum (testes e sistemas sem Lixeira do Windows)
# ---------------------------------------------------------------------------
class LixeiraPasta(Lixeira):
    def __init__(self, pasta: Path) -> None:
        self.pasta = Path(pasta)
        self.indice = self.pasta / "indice.json"

    def _ler(self) -> list[dict]:
        try:
            return json.loads(self.indice.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def _gravar(self, itens: list[dict]) -> None:
        self.indice.write_text(json.dumps(itens, ensure_ascii=False), encoding="utf-8")

    def enviar(self, caminho: str) -> float:
        if not os.path.lexists(caminho):
            raise ErroLixeira("não existe")
        self.pasta.mkdir(parents=True, exist_ok=True)
        momento = time.time()
        guardado = self.pasta / uuid.uuid4().hex
        shutil.move(caminho, guardado)
        itens = self._ler()
        itens.append({"original": caminho, "guardado": str(guardado), "data": momento})
        self._gravar(itens)
        return momento

    def restaurar(self, caminho_original: str, depois_de: float) -> None:
        if os.path.lexists(caminho_original):
            raise ErroLixeira("já existe algo no local original (o Nomad não sobrescreve)")
        itens = self._ler()
        achados = [i for i in itens if i["original"] == caminho_original and i["data"] >= depois_de - 120
                   and os.path.lexists(i["guardado"])]
        if not achados:
            raise ErroLixeira("o item não foi encontrado na Lixeira")
        item = max(achados, key=lambda i: i["data"])
        shutil.move(item["guardado"], caminho_original)
        itens.remove(item)
        self._gravar(itens)


def lixeira_padrao(pasta_testes: Path) -> Lixeira:
    return LixeiraWindows() if os.name == "nt" else LixeiraPasta(pasta_testes)
