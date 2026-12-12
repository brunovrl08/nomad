"""
Acesso REAL ao Windows para o porteiro: descobre onde um caminho realmente
leva antes de classificá-lo.

Como funciona a resolução de um caminho (a parte mais delicada):

  O caminho é percorrido PARTE POR PARTE, sem deixar o Windows seguir links
  sozinho. Em cada parte:
    - se não existe, o resto é anexado como está (caminho a ser criado);
    - se é symlink ou junction, o destino é lido (os.readlink) e analisado:
        * destino de rede (\\\\servidor\\...) → para tudo e marca como REDE,
          sem nunca tocar a rede (seguir um link de rede já enviaria as
          credenciais do Windows para aquele servidor);
        * destino local → a caminhada continua a partir do destino;
    - há limite de saltos (laços de links viram "desconhecido").
  Unidades 'subst' e unidades de rede mapeadas são identificadas antes.
  No fim, nomes curtos 8.3 (PROGRA~1) são expandidos e, se o arquivo tiver
  outros nomes (hardlinks), todos são listados.

  O resultado é sempre (volume, caminho dentro do volume). Comparar por volume,
  e não pela letra, neutraliza várias letras para o mesmo disco e pastas de
  montagem.

As pastas que definem as zonas protegidas vêm de APIs do Windows (pasta do
sistema e Known Folders de máquina), não de variáveis de ambiente, que um
malware pode alterar.
"""
from __future__ import annotations

import ctypes
import ntpath
import os
import re
import stat
import struct
import time
import uuid
from ctypes import wintypes
from dataclasses import dataclass

from .normalizacao import CaminhoInvalido, CaminhoTextual, normalizar_caminho
from .sistema import VOLUME_REDE, Contagem, InfoProcesso, Localizacao, PastasSistema, Resolucao

FILE_ATTRIBUTE_DIRECTORY = 0x10
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003     # junction / ponto de montagem
IO_REPARSE_TAG_SYMLINK = 0xA000000C
DRIVE_REMOTE = 4
MAX_SALTOS = 40
MAX_HARDLINKS = 64
TEMPO_MAXIMO_CONTAGEM = 3.0   # segundos

# Known Folders (valores fixos da API do Windows)
FOLDERID = {
    "PROGRAM_FILES": "{905e63b6-c1bf-494e-b29c-65b732d3d21a}",
    "PROGRAM_FILES_X86": "{7C5A40EF-A0FB-4BFC-874A-C0F2E0B9FA8E}",
    "PROGRAM_DATA": "{62AB5D82-FDC1-4DC3-A9DD-070D1D495D97}",
    "USER_PROFILES": "{0762D272-C50A-4BB0-A382-697DCD729B80}",
    "PROFILE": "{5E6C858F-0E22-4760-9AFE-EA3317B67173}",
    "ROAMING_APP_DATA": "{3EB685DB-65F9-4CF6-A03A-E3EF65729F3D}",
    "LOCAL_APP_DATA": "{F1B32785-6FBA-4FCF-9D55-7B8E7F157091}",
    "PUBLIC": "{DFDF76A2-C82A-4D63-906A-5644AC457385}",
}


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


@dataclass
class _Caminhada:
    raiz: str                     # "C:\\" ou "\\\\?\\Volume{...}\\"
    componentes: list[str]
    existe: bool
    n_existentes: int = 0         # quantos componentes do início existem
    eh_link: bool = False
    remoto: str | None = None     # destino de rede, se o caminho leva à rede
    certo: bool = True
    aviso: str | None = None
    estado: os.stat_result | None = None


def _juntar(raiz: str, comps: list[str]) -> str:
    return raiz + "\\".join(comps)


def _longo(caminho: str) -> str:
    """Prefixo \\\\?\\ para caminhos longos (o caminho já está normalizado)."""
    if len(caminho) > 240 and re.match(r"^[A-Za-z]:\\", caminho):
        return "\\\\?\\" + caminho
    return caminho


def _dividir(caminho: str) -> tuple[str, list[str]] | None:
    """Separa raiz e partes. Aceita 'C:\\...' e '\\\\?\\Volume{...}\\...'."""
    if re.match(r"^[A-Za-z]:(\\|$)", caminho):
        return caminho[0].upper() + ":\\", [p for p in caminho[3:].split("\\") if p]
    m = re.match(r"^\\\\\?\\(Volume\{[0-9A-Fa-f-]+\})(\\|$)", caminho)
    if m:
        return f"\\\\?\\{m.group(1)}\\", [p for p in caminho[m.end():].split("\\") if p]
    return None


def _lexico(comps: list[str]) -> list[str] | None:
    """Resolve '.' e '..' sem tocar o disco. None se tentar subir acima da raiz."""
    saida: list[str] = []
    for c in comps:
        if c in ("", "."):
            continue
        if c == "..":
            if not saida:
                return None
            saida.pop()
        else:
            saida.append(c)
    return saida


class SistemaWindows:
    """Implementação de SistemaArquivos para o Windows real."""

    def __init__(self, raiz_nomad: str | os.PathLike) -> None:
        if os.name != "nt":
            raise RuntimeError("SistemaWindows só funciona no Windows")
        if struct.calcsize("P") != 8:
            raise RuntimeError("o Nomad exige o Python de 64 bits")
        self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        self._ole32 = ctypes.WinDLL("ole32", use_last_error=True)
        self._configurar_api()
        self._ids_volume: dict[str, str] = {}
        self._exibicao_volume: dict[str, str] = {}
        self._variaveis = self._montar_variaveis()
        self._pastas = self._montar_pastas(os.fspath(raiz_nomad))

    # ------------------------------------------------------------- API ----
    def _configurar_api(self) -> None:
        k = self._k32
        k.GetSystemWindowsDirectoryW.argtypes = [wintypes.LPWSTR, wintypes.UINT]
        k.GetSystemWindowsDirectoryW.restype = wintypes.UINT
        k.GetLongPathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        k.GetLongPathNameW.restype = wintypes.DWORD
        k.QueryDosDeviceW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        k.QueryDosDeviceW.restype = wintypes.DWORD
        k.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
        k.GetDriveTypeW.restype = wintypes.UINT
        k.GetVolumeNameForVolumeMountPointW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        k.GetVolumeNameForVolumeMountPointW.restype = wintypes.BOOL
        k.GetVolumePathNamesForVolumeNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
                                                       ctypes.POINTER(wintypes.DWORD)]
        k.GetVolumePathNamesForVolumeNameW.restype = wintypes.BOOL
        k.FindFirstFileNameW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                         wintypes.LPWSTR]
        k.FindFirstFileNameW.restype = wintypes.HANDLE
        k.FindNextFileNameW.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR]
        k.FindNextFileNameW.restype = wintypes.BOOL
        k.FindClose.argtypes = [wintypes.HANDLE]
        k.FindClose.restype = wintypes.BOOL
        self._shell32.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(_GUID), wintypes.DWORD, wintypes.HANDLE,
                                                       ctypes.POINTER(ctypes.c_void_p)]
        self._shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        self._ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        self._ole32.CoTaskMemFree.restype = None

    def _pasta_windows(self) -> str:
        buf = ctypes.create_unicode_buffer(32768)
        n = self._k32.GetSystemWindowsDirectoryW(buf, 32768)
        if not n or n >= 32768:
            raise RuntimeError("não foi possível descobrir a pasta do Windows")
        return buf.value

    def _pasta_conhecida(self, nome: str) -> str | None:
        guid = _GUID.from_buffer_copy(uuid.UUID(FOLDERID[nome]).bytes_le)
        ponteiro = ctypes.c_void_p()
        hr = self._shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ponteiro))
        try:
            if hr != 0 or not ponteiro.value:
                return None
            return ctypes.wstring_at(ponteiro.value)
        finally:
            if ponteiro.value:
                self._ole32.CoTaskMemFree(ponteiro)

    def _dispositivo_da_unidade(self, letra: str) -> str:
        buf = ctypes.create_unicode_buffer(1024)
        n = self._k32.QueryDosDeviceW(f"{letra}:", buf, 1024)
        return buf.value if n else ""

    def _id_volume(self, raiz: str) -> str:
        """Identificador estável do volume ("\\\\?\\Volume{...}\\")."""
        chave = raiz.casefold()
        if chave in self._ids_volume:
            return self._ids_volume[chave]
        if raiz.startswith("\\\\?\\"):
            vid = raiz
        else:
            buf = ctypes.create_unicode_buffer(64)
            if self._k32.GetVolumeNameForVolumeMountPointW(raiz, buf, 64):
                vid = buf.value
            else:
                vid = f"UNIDADE-{raiz[0].upper()}"    # raro: unidade sem GUID
        self._ids_volume[chave] = vid.casefold()
        return self._ids_volume[chave]

    def _exibir_raiz(self, raiz: str) -> str:
        """Para mostrar ao usuário: troca \\\\?\\Volume{...}\\ pela letra, se houver."""
        if not raiz.startswith("\\\\?\\"):
            return raiz
        if raiz in self._exibicao_volume:
            return self._exibicao_volume[raiz]
        exib = raiz
        buf = ctypes.create_unicode_buffer(1024)
        tamanho = wintypes.DWORD(0)
        if self._k32.GetVolumePathNamesForVolumeNameW(raiz, buf, 1024, ctypes.byref(tamanho)) and buf.value:
            exib = buf.value      # primeira letra/pasta de montagem
        self._exibicao_volume[raiz] = exib
        return exib

    def _nomes_longos(self, raiz: str, comps: list[str], n_existentes: int) -> tuple[list[str], bool]:
        """Expande nomes curtos 8.3 na parte que existe."""
        if n_existentes == 0:
            return comps, True
        parte = _juntar(raiz, comps[:n_existentes])
        entrada = _longo(parte)
        tamanho = 32768
        buf = ctypes.create_unicode_buffer(tamanho)
        n = self._k32.GetLongPathNameW(entrada, buf, tamanho)
        if not n or n >= tamanho:
            # Sem conseguir expandir: só é confiável se não houver cara de nome curto.
            return comps, not any("~" in c for c in comps[:n_existentes])
        longo = buf.value
        if entrada.startswith("\\\\?\\") and not raiz.startswith("\\\\?\\") and longo.startswith("\\\\?\\"):
            longo = longo[4:]
        if not longo.casefold().startswith(raiz.casefold()):
            return comps, not any("~" in c for c in comps[:n_existentes])
        novos = [p for p in longo[len(raiz):].split("\\") if p]
        if len(novos) != n_existentes:
            return comps, False
        return novos + comps[n_existentes:], True

    def _outros_nomes(self, caminho: str) -> list[str] | None:
        """Todos os nomes (hardlinks) do arquivo, relativos à raiz do volume.

        None se não foi possível listar (o chamador trata como incerto)."""
        invalido = ctypes.c_void_p(-1).value
        capacidade = 32768                       # comporta qualquer caminho do Windows
        buf = ctypes.create_unicode_buffer(capacidade)
        tamanho = wintypes.DWORD(capacidade)
        h = self._k32.FindFirstFileNameW(_longo(caminho), 0, ctypes.byref(tamanho), buf)
        if h is None or h == invalido:
            return None
        nomes = [buf.value]
        try:
            while len(nomes) < MAX_HARDLINKS:
                tamanho = wintypes.DWORD(capacidade)
                if not self._k32.FindNextFileNameW(h, ctypes.byref(tamanho), buf):
                    break
                nomes.append(buf.value)
        finally:
            self._k32.FindClose(h)
        return nomes

    # ---------------------------------------------------- caminhada -------
    def _expandir_raiz(self, raiz: str, comps: list[str], saltos: int) -> tuple[str, list[str], str | None, int]:
        """Resolve unidades 'subst' e detecta unidades de rede mapeadas."""
        while re.match(r"^[A-Za-z]:\\$", raiz):
            letra = raiz[0]
            dispositivo = self._dispositivo_da_unidade(letra)
            if dispositivo.startswith("\\??\\"):                     # subst
                alvo = dispositivo[4:]
                if alvo.upper().startswith("UNC\\"):
                    return raiz, comps, "\\\\" + alvo[4:], saltos
                dividido = _dividir(alvo)
                if dividido is None:
                    return raiz, comps, None, MAX_SALTOS + 1
                raiz, comps = dividido[0], dividido[1] + comps
                saltos += 1
                if saltos > MAX_SALTOS:
                    break
                continue
            disp = dispositivo.casefold()
            if (self._k32.GetDriveTypeW(raiz) == DRIVE_REMOTE or "redirector" in disp
                    or disp.startswith("\\device\\mup")):
                return raiz, comps, f"{letra}:\\ (unidade de rede)", saltos
            break
        return raiz, comps, None, saltos

    def _interpretar_alvo(self, alvo: str, raiz: str, base: list[str]) -> tuple[str, object]:
        """Classifica o destino de um link: ('remoto', unc) | ('local', (raiz, comps)) | ('estranho', None)."""
        a = alvo
        if a.startswith("\\\\?\\") or a.startswith("\\??\\"):
            resto = a[4:]
            if resto.upper().startswith("UNC\\"):
                return "remoto", "\\\\" + resto[4:]
            dividido = _dividir(resto) or _dividir("\\\\?\\" + resto)
            return ("local", dividido) if dividido else ("estranho", None)
        if a.startswith("\\\\"):
            return "remoto", a
        dividido = _dividir(a)
        if dividido:
            return "local", dividido
        if a.startswith("\\"):                       # relativo à raiz da unidade do link
            comps = _lexico([p for p in a.split("\\")])
            return ("local", (raiz, comps)) if comps is not None else ("estranho", None)
        comps = _lexico(base + a.split("\\"))        # relativo à pasta do link
        return ("local", (raiz, comps)) if comps is not None else ("estranho", None)

    def _caminhar(self, raiz: str, comps: list[str], seguir_ultimo: bool) -> _Caminhada:
        saltos = 0
        raiz, pend, remoto, saltos = self._expandir_raiz(raiz, list(comps), saltos)
        if remoto:
            return _Caminhada(raiz, pend, False, remoto=remoto)
        if saltos > MAX_SALTOS:
            return _Caminhada(raiz, pend, False, certo=False, aviso="unidade virtual não resolvida")
        try:
            estado: os.stat_result | None = os.lstat(raiz)
        except OSError:
            return _Caminhada(raiz, pend, False, certo=False, aviso="unidade inexistente ou inacessível")
        atual: list[str] = []
        while pend:
            comp = pend.pop(0)
            cand = atual + [comp]
            caminho = _juntar(raiz, cand)
            try:
                st = os.lstat(_longo(caminho))
            except (FileNotFoundError, NotADirectoryError):
                return _Caminhada(raiz, cand + pend, False, n_existentes=len(atual))
            except OSError as e:
                return _Caminhada(raiz, cand + pend, False, n_existentes=len(atual), certo=False,
                                  aviso=f"sem acesso para verificar {caminho}: {e.strerror}")
            atributos = getattr(st, "st_file_attributes", 0)
            tag = getattr(st, "st_reparse_tag", 0)
            if atributos & FILE_ATTRIBUTE_REPARSE_POINT and tag in (IO_REPARSE_TAG_MOUNT_POINT,
                                                                    IO_REPARSE_TAG_SYMLINK):
                if not pend and not seguir_ultimo:
                    return _Caminhada(raiz, cand, True, n_existentes=len(cand), eh_link=True, estado=st)
                saltos += 1
                if saltos > MAX_SALTOS:
                    return _Caminhada(raiz, cand + pend, False, certo=False, aviso="links demais (possível laço)")
                try:
                    alvo = os.readlink(_longo(caminho))
                except OSError:
                    return _Caminhada(raiz, cand + pend, False, certo=False, aviso=f"link ilegível: {caminho}")
                tipo, valor = self._interpretar_alvo(alvo, raiz, atual)
                if tipo == "remoto":
                    return _Caminhada(raiz, cand + pend, False, remoto=str(valor))
                if tipo != "local":
                    return _Caminhada(raiz, cand + pend, False, certo=False,
                                      aviso=f"link para destino não suportado: {alvo}")
                nova_raiz, novos = valor  # type: ignore[misc]
                nova_raiz, pend, remoto, saltos = self._expandir_raiz(nova_raiz, list(novos) + pend, saltos)
                if remoto:
                    return _Caminhada(nova_raiz, pend, False, remoto=remoto)
                if saltos > MAX_SALTOS:
                    return _Caminhada(nova_raiz, pend, False, certo=False, aviso="links demais (possível laço)")
                raiz, atual = nova_raiz, []
                try:
                    estado = os.lstat(raiz)     # o link pode apontar para a raiz de um volume
                except OSError:
                    return _Caminhada(raiz, pend, False, certo=False, aviso="destino de link inacessível")
                continue
            atual = cand
            estado = st
        return _Caminhada(raiz, atual, True, n_existentes=len(atual), estado=estado)

    def _localizar(self, c: _Caminhada) -> tuple[Localizacao, bool]:
        if c.remoto:
            return Localizacao(VOLUME_REDE, c.remoto.lstrip("\\"), c.remoto), True
        comps, ok = self._nomes_longos(c.raiz, c.componentes, c.n_existentes)
        rel = "\\".join(comps)
        return Localizacao(self._id_volume(c.raiz), rel, self._exibir_raiz(c.raiz) + rel), ok

    # ----------------------------------------------------- interface ------
    def variaveis(self) -> dict[str, str]:
        return dict(self._variaveis)

    def pastas(self) -> PastasSistema:
        return self._pastas

    def resolver(self, caminho: CaminhoTextual) -> Resolucao:
        if caminho.unc:
            loc = Localizacao(VOLUME_REDE, caminho.exibicao.lstrip("\\"), caminho.exibicao)
            return Resolucao(existe=False, eh_pasta=False, objeto=loc, destinos=(loc,))
        comps = list(caminho.componentes)
        obj = self._caminhar(caminho.raiz, comps, seguir_ultimo=False)
        real = self._caminhar(caminho.raiz, comps, seguir_ultimo=True) if obj.eh_link else obj
        objeto, ok1 = self._localizar(obj)
        destino, ok2 = self._localizar(real)
        destinos = [destino]
        avisos = [a for a in (obj.aviso, real.aviso) if a]

        eh_pasta = bool(real.estado is not None and stat.S_ISDIR(real.estado.st_mode))
        hardlinks_ok = True
        if real.existe and real.estado is not None and not eh_pasta and not real.remoto \
                and getattr(real.estado, "st_nlink", 1) > 1:
            nomes = self._outros_nomes(_juntar(real.raiz, real.componentes))
            if nomes is None:
                hardlinks_ok = False
                avisos.append("o arquivo tem outros nomes (hardlinks) que não puderam ser listados")
            for nome in nomes or []:
                rel = nome.lstrip("\\")
                loc = Localizacao(destino.volume, rel, self._exibir_raiz(real.raiz) + rel)
                if not loc.igual_a(destino):
                    destinos.append(loc)

        identidade = None
        if obj.existe and obj.estado is not None:
            st = obj.estado
            identidade = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns,
                          getattr(st, "st_file_attributes", 0), obj.eh_link)
        return Resolucao(
            existe=obj.existe, eh_pasta=eh_pasta, objeto=objeto, destinos=tuple(destinos),
            eh_link=obj.eh_link, certo=obj.certo and real.certo and ok1 and ok2 and hardlinks_ok,
            avisos=tuple(avisos), identidade=identidade,
        )

    def contar_itens(self, caminho: CaminhoTextual, limite: int) -> Contagem:
        real = self._caminhar(caminho.raiz, list(caminho.componentes), seguir_ultimo=True)
        if not real.existe or real.remoto:
            return Contagem(0, True)
        inicio = time.monotonic()
        itens = links = 0
        pilha = [_longo(_juntar(real.raiz, real.componentes))]
        while pilha:
            pasta = pilha.pop()
            try:
                with os.scandir(pasta) as entradas:
                    for e in entradas:
                        itens += 1
                        try:
                            # Só symlink/junction contam como link. Arquivos do OneDrive também
                            # são "reparse points", mas são arquivos normais.
                            eh_link = e.is_symlink() or bool(getattr(e, "is_junction", lambda: False)())
                            eh_pasta = not eh_link and e.is_dir(follow_symlinks=False)
                        except OSError:
                            continue
                        if eh_link:
                            links += 1            # nunca seguir links ao contar
                        elif eh_pasta:
                            pilha.append(e.path)
                        if itens >= limite or time.monotonic() - inicio > TEMPO_MAXIMO_CONTAGEM:
                            return Contagem(itens, False, links)
            except OSError:
                continue
        return Contagem(itens, True, links)

    # ------------------------------------------------------ montagem ------
    def _montar_variaveis(self) -> dict[str, str]:
        windows = self._pasta_windows()
        v = {"SYSTEMROOT": windows, "WINDIR": windows, "SYSTEMDRIVE": windows[:2]}
        mapa = {
            "PROGRAM_FILES": ("PROGRAMFILES", "PROGRAMW6432"),
            "PROGRAM_FILES_X86": ("PROGRAMFILES(X86)",),
            "PROGRAM_DATA": ("PROGRAMDATA", "ALLUSERSPROFILE"),
            "PROFILE": ("USERPROFILE",),
            "ROAMING_APP_DATA": ("APPDATA",),
            "LOCAL_APP_DATA": ("LOCALAPPDATA",),
            "PUBLIC": ("PUBLIC",),
        }
        for pasta, nomes in mapa.items():
            valor = self._pasta_conhecida(pasta)
            if valor:
                for nome in nomes:
                    v[nome] = valor
        if "LOCALAPPDATA" in v:
            v["TEMP"] = v["TMP"] = v["LOCALAPPDATA"] + "\\Temp"
        return v

    def _local(self, caminho: str | None) -> Localizacao | None:
        if not caminho:
            return None
        try:
            ct = normalizar_caminho(caminho, {})
        except (CaminhoInvalido, ValueError):
            return None
        return self.resolver(ct).destinos[0]

    def _perfis_registrados(self, windows: str) -> list[str]:
        import winreg
        caminhos: list[str] = []
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList") as chave:
                i = 0
                while True:
                    try:
                        sid = winreg.EnumKey(chave, i)
                    except OSError:
                        break
                    i += 1
                    try:
                        with winreg.OpenKey(chave, sid) as sub:
                            valor, _ = winreg.QueryValueEx(sub, "ProfileImagePath")
                    except OSError:
                        continue
                    if isinstance(valor, str):
                        # Expande só com valores confiáveis.
                        # A substituição usa função (lambda) para que as barras de
                        # "C:\Windows" não sejam lidas como códigos especiais do re.
                        valor = re.sub("%systemdrive%", lambda _m: windows[:2], valor, flags=re.IGNORECASE)
                        valor = re.sub("%systemroot%", lambda _m: windows, valor, flags=re.IGNORECASE)
                        if "%" not in valor:
                            caminhos.append(valor)
        except OSError:
            pass
        return caminhos

    def _montar_pastas(self, raiz_nomad: str) -> PastasSistema:
        windows_txt = self._pasta_windows()
        windows = self._local(windows_txt)
        if windows is None:
            raise RuntimeError("não foi possível localizar a pasta do Windows")
        pf = self._pasta_conhecida("PROGRAM_FILES")
        pf86 = self._pasta_conhecida("PROGRAM_FILES_X86")
        pd = self._pasta_conhecida("PROGRAM_DATA")
        usuarios = self._local(self._pasta_conhecida("USER_PROFILES") or windows_txt[:2] + "\\Users")
        perfil = self._local(self._pasta_conhecida("PROFILE"))
        nomad = self._local(raiz_nomad)
        if usuarios is None or perfil is None or nomad is None:
            raise RuntimeError("não foi possível localizar as pastas de usuário ou a raiz do Nomad")

        programas = tuple(l for l in (self._local(pf), self._local(pf86), self._local(pd)) if l)
        defender_txt = []
        for base in (pd and pd + r"\Microsoft", pf, pf86):
            if base:
                defender_txt += [base + r"\Windows Defender", base + r"\Windows Defender Advanced Threat Protection"]
        defender = tuple(l for l in (self._local(t) for t in defender_txt) if l)
        outros = tuple(l for l in (self._local(p) for p in self._perfis_registrados(windows_txt))
                       if l and not l.dentro_de(usuarios))
        segredos = tuple(l for l in (self._local(ntpath.join(raiz_nomad, "config")),) if l)
        return PastasSistema(
            windows=windows, programas=programas, usuarios=usuarios, perfil_atual=perfil,
            outros_perfis=outros, defender=defender, nomad=nomad, nomad_segredos=segredos,
            volume_sistema=windows.volume,
        )


class ProcessosWindows:
    """Informações de processos via psutil (que vai junto no Python portátil)."""

    def __init__(self) -> None:
        try:
            import psutil
        except ImportError as e:
            raise RuntimeError("o pacote psutil não está instalado no Python do Nomad") from e
        self._psutil = psutil

    def info(self, pid: int) -> InfoProcesso | None:
        ps = self._psutil
        try:
            p = ps.Process(pid)
            criado = p.create_time()
        except ps.NoSuchProcess:
            return None
        except (ps.AccessDenied, OSError):
            return InfoProcesso(pid, "", None, None)
        try:
            nome = p.name()
        except (ps.AccessDenied, ps.NoSuchProcess, OSError):
            nome = ""
        try:
            exe = p.exe() or None
        except (ps.AccessDenied, ps.NoSuchProcess, OSError):
            exe = None
        return InfoProcesso(pid, nome, exe, criado)

    def pids_do_nomad(self) -> frozenset[int]:
        ps = self._psutil
        eu = ps.Process()
        pids = {eu.pid}
        try:
            pids |= {c.pid for c in eu.children(recursive=True)}
        except (ps.AccessDenied, ps.NoSuchProcess):
            pass
        return frozenset(pids)
