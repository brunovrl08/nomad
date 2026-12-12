"""
Simulador de sistema de arquivos e processos do Windows, para os testes.

Imita o que importa para o porteiro: maiúsculas/minúsculas, nomes 8.3,
junctions/symlinks (inclusive no meio do caminho e em cadeia), subst,
hardlinks, links para a rede, pastas sem acesso e unidades diferentes.
Assim a lógica de classificação pode ser testada em qualquer computador.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from nomad.normalizacao import CaminhoTextual
from nomad.sistema import (
    VOLUME_REDE, Contagem, InfoProcesso, Localizacao, PastasSistema, Resolucao,
)

VOLUMES = {"C": "VOL-SISTEMA", "D": "VOL-DADOS", "E": "VOL-NOMAD"}


@dataclass
class _No:
    tipo: str                 # "pasta" | "arquivo" | "link"
    ident: int
    alvo: str | None = None   # para links
    grupo: int | None = None  # hardlinks compartilham o grupo
    versao: int = 0


@dataclass
class _Caminhada:
    letra: str
    componentes: list[str]
    existe: bool
    eh_link: bool = False
    remoto: str | None = None
    certo: bool = True
    no: _No | None = None


class SistemaSimulado:
    def __init__(self) -> None:
        self._ids = itertools.count(1)
        self.nos: dict[str, _No] = {}
        self.grafia: dict[str, str] = {}             # chave → caminho com a grafia original
        self.curtos: dict[tuple[str, str], str] = {}  # (chave da pasta, nome curto) → nome longo
        self.subst: dict[str, str] = {}
        self.inacessiveis: set[str] = set()
        for letra in VOLUMES:
            self._registrar(f"{letra}:", _No("pasta", next(self._ids)))
        self._montar_padrao()

    # ----------------------------------------------------------- montagem --
    @staticmethod
    def _chave(caminho: str) -> str:
        return caminho.rstrip("\\").casefold()

    def _registrar(self, caminho: str, no: _No) -> None:
        caminho = caminho.rstrip("\\")
        self.nos[self._chave(caminho)] = no
        self.grafia[self._chave(caminho)] = caminho

    def pasta(self, caminho: str) -> None:
        partes = caminho.rstrip("\\").split("\\")
        for i in range(1, len(partes) + 1):
            p = "\\".join(partes[:i])
            if self._chave(p) not in self.nos:
                self._registrar(p, _No("pasta", next(self._ids)))

    def arquivo(self, caminho: str) -> None:
        self.pasta(caminho.rsplit("\\", 1)[0])
        self._registrar(caminho, _No("arquivo", next(self._ids)))

    def link(self, caminho: str, alvo: str) -> None:
        """Junction ou symlink (para o porteiro tanto faz)."""
        self.pasta(caminho.rsplit("\\", 1)[0])
        self._registrar(caminho, _No("link", next(self._ids), alvo=alvo))

    def hardlink(self, novo: str, existente: str) -> None:
        orig = self.nos[self._chave(existente)]
        if orig.grupo is None:
            orig.grupo = orig.ident
        self.pasta(novo.rsplit("\\", 1)[0])
        self.nos[self._chave(novo)] = orig     # o MESMO arquivo, com outro nome
        self.grafia[self._chave(novo)] = novo

    def nome_curto(self, caminho_longo: str, curto: str) -> None:
        pai, nome = caminho_longo.rsplit("\\", 1)
        self.curtos[(self._chave(pai), curto.casefold())] = nome

    def remover(self, caminho: str) -> None:
        k = self._chave(caminho)
        for chave in [c for c in self.nos if c == k or c.startswith(k + "\\")]:
            del self.nos[chave]
            del self.grafia[chave]

    def alterar(self, caminho: str) -> None:
        self.nos[self._chave(caminho)].versao += 1

    def _montar_padrao(self) -> None:
        for p in (
            r"C:\Windows\System32\kernel32.dll", r"C:\Windows\System32\drivers\etc\hosts",
            r"C:\Windows\System32\svchost.exe", r"C:\Windows\System32\csrss.exe",
            r"C:\Windows\SysWOW64\kernel32.dll", r"C:\Windows\explorer.exe",
            r"C:\Program Files\App\app.exe", r"C:\Program Files (x86)\Velho\velho.exe",
            r"C:\ProgramData\Empresa\config.ini",
            r"C:\ProgramData\Microsoft\Windows Defender\Platform\4.18\MsMpEng.exe",
            r"C:\Users\Ana\Documents\nota.txt", r"C:\Users\Ana\Desktop\foto.jpg",
            r"C:\Users\Ana\AppData\Roaming\svch0st.exe", r"C:\Users\Ana\AppData\Local\Temp\x.tmp",
            r"C:\Users\Bia\Documents\segredo.txt", r"C:\Users\Public\Documents\aviso.txt",
            r"C:\pagefile.sys", r"C:\$Recycle.Bin\S-1-5-21\x", r"C:\Python312\python.exe",
            r"D:\Dados\planilha.xlsx",
            r"E:\iniciar_nomad.bat", r"E:\nomad\porteiro.py", r"E:\nomad\regras.json",
            r"E:\nomad\manifesto.json", r"E:\pcs\PC1\logs\2026-11-03.jsonl", r"E:\quarentena\indice.json",
            r"E:\config\virustotal.json", r"E:\motor\koboldcpp.exe",
        ):
            self.arquivo(p)
        self.pasta(r"C:\Users\Ana\Downloads")
        self.pasta(r"C:\Users\Bia\Downloads")
        self.nome_curto(r"C:\Program Files", "PROGRA~1")
        self.nome_curto(r"C:\Program Files (x86)", "PROGRA~2")
        self.nome_curto(r"C:\Users\Ana\Documents", "DOCUME~1")

    # ------------------------------------------------------- caminhada ----
    def _caminhar(self, letra: str, comps: list[str], seguir_ultimo: bool) -> _Caminhada:
        saltos = 0
        pend = list(comps)
        while letra in self.subst:
            base = self.subst[letra]
            letra, pend = base[0].upper(), [p for p in base[3:].split("\\") if p] + pend
            saltos += 1
            if saltos > 40:
                return _Caminhada(letra, pend, False, certo=False)
        atual: list[str] = []
        ultimo_no = self.nos.get(self._chave(f"{letra}:"))
        while pend:
            comp = pend.pop(0)
            chave_pai = self._chave("\\".join([f"{letra}:"] + atual))
            comp = self.curtos.get((chave_pai, comp.casefold()), comp)
            cand = atual + [comp]
            k = self._chave("\\".join([f"{letra}:"] + cand))
            if k in self.inacessiveis:
                return _Caminhada(letra, cand + pend, False, certo=False)
            no = self.nos.get(k)
            if no is None:
                return _Caminhada(letra, cand + pend, False)
            cand[-1] = self.grafia[k].rsplit("\\", 1)[-1]
            if no.tipo == "link" and (pend or seguir_ultimo):
                saltos += 1
                if saltos > 40:
                    return _Caminhada(letra, cand + pend, False, certo=False)
                alvo = no.alvo or ""
                if alvo.startswith("\\\\"):
                    return _Caminhada(letra, cand + pend, False, remoto=alvo)
                letra, pend = alvo[0].upper(), [p for p in alvo[3:].split("\\") if p] + pend
                while letra in self.subst:
                    base = self.subst[letra]
                    letra, pend = base[0].upper(), [p for p in base[3:].split("\\") if p] + pend
                atual = []
                continue
            atual = cand
            ultimo_no = no
            if no.tipo == "link" and not pend:
                return _Caminhada(letra, atual, True, eh_link=True, no=no)
        return _Caminhada(letra, atual, True, no=ultimo_no)

    @staticmethod
    def _loc(c: _Caminhada) -> Localizacao:
        if c.remoto:
            return Localizacao(VOLUME_REDE, c.remoto[2:], c.remoto)
        rel = "\\".join(c.componentes)
        return Localizacao(VOLUMES.get(c.letra, f"VOL-{c.letra}"), rel, f"{c.letra}:\\{rel}")

    # ---------------------------------------------------- interface -------
    def variaveis(self) -> dict[str, str]:
        return {
            "SYSTEMROOT": r"C:\Windows", "WINDIR": r"C:\Windows", "SYSTEMDRIVE": "C:",
            "PROGRAMFILES": r"C:\Program Files", "PROGRAMW6432": r"C:\Program Files",
            "PROGRAMFILES(X86)": r"C:\Program Files (x86)", "PROGRAMDATA": r"C:\ProgramData",
            "ALLUSERSPROFILE": r"C:\ProgramData", "USERPROFILE": r"C:\Users\Ana",
            "APPDATA": r"C:\Users\Ana\AppData\Roaming", "LOCALAPPDATA": r"C:\Users\Ana\AppData\Local",
            "TEMP": r"C:\Users\Ana\AppData\Local\Temp", "TMP": r"C:\Users\Ana\AppData\Local\Temp",
            "PUBLIC": r"C:\Users\Public",
        }

    def pastas(self) -> PastasSistema:
        def l(caminho: str) -> Localizacao:
            letra, rel = caminho[0], caminho[3:]
            return Localizacao(VOLUMES[letra], rel, caminho)

        return PastasSistema(
            windows=l(r"C:\Windows"),
            programas=(l(r"C:\Program Files"), l(r"C:\Program Files (x86)"), l(r"C:\ProgramData")),
            usuarios=l(r"C:\Users"),
            perfil_atual=l(r"C:\Users\Ana"),
            outros_perfis=(),
            defender=(l(r"C:\ProgramData\Microsoft\Windows Defender"), l(r"C:\Program Files\Windows Defender")),
            nomad=l("E:\\"),
            nomad_segredos=(l(r"E:\config"),),
            volume_sistema=VOLUMES["C"],
        )

    def resolver(self, caminho: CaminhoTextual) -> Resolucao:
        letra, comps = caminho.raiz[0].upper(), list(caminho.componentes)
        obj = self._caminhar(letra, comps, seguir_ultimo=False)
        real = self._caminhar(letra, comps, seguir_ultimo=True) if obj.eh_link else obj
        destinos = [self._loc(real)]
        if real.existe and real.no is not None and real.no.grupo is not None:
            for k, no in self.nos.items():
                if no is real.no:
                    g = self.grafia[k]
                    destinos.append(Localizacao(VOLUMES[g[0].upper()], g[3:], g))
        eh_pasta = bool(real.existe and real.no is not None and real.no.tipo == "pasta")
        ident = (obj.no.ident, obj.no.versao, obj.no.tipo) if obj.existe and obj.no else None
        return Resolucao(
            existe=obj.existe, eh_pasta=eh_pasta, objeto=self._loc(obj), destinos=tuple(destinos),
            eh_link=obj.eh_link, certo=obj.certo and real.certo, identidade=ident,
        )

    def contar_itens(self, caminho: CaminhoTextual, limite: int) -> Contagem:
        real = self._caminhar(caminho.raiz[0].upper(), list(caminho.componentes), True)
        if not real.existe:
            return Contagem(0, True)
        prefixo = self._chave("\\".join([f"{real.letra}:"] + real.componentes)) + "\\"
        itens = [no for k, no in self.nos.items() if k.startswith(prefixo)]
        links = sum(1 for no in itens if no.tipo == "link")
        if len(itens) > limite:
            return Contagem(limite, False, links)
        return Contagem(len(itens), True, links)


@dataclass
class ProcessosSimulados:
    processos: dict[int, InfoProcesso] = field(default_factory=dict)
    do_nomad: set[int] = field(default_factory=set)

    def adicionar(self, pid: int, nome: str, executavel: str | None, criado_em: float = 1000.0) -> None:
        self.processos[pid] = InfoProcesso(pid, nome, executavel, criado_em)

    def info(self, pid: int) -> InfoProcesso | None:
        return self.processos.get(pid)

    def pids_do_nomad(self) -> frozenset[int]:
        return frozenset(self.do_nomad)


def processos_padrao() -> ProcessosSimulados:
    p = ProcessosSimulados()
    p.adicionar(4, "System", None)
    p.adicionar(600, "csrss.exe", None)                                     # protegido: sem caminho visível
    p.adicionar(700, "lsass.exe", r"C:\Windows\System32\lsass.exe")
    p.adicionar(800, "svchost.exe", r"C:\Windows\System32\svchost.exe")
    p.adicionar(900, "MsMpEng.exe", r"C:\ProgramData\Microsoft\Windows Defender\Platform\4.18\MsMpEng.exe")
    p.adicionar(1200, "svch0st.exe", r"C:\Users\Ana\AppData\Roaming\svch0st.exe")
    p.adicionar(1300, "csrss.exe", r"C:\Users\Ana\AppData\Roaming\csrss.exe")   # disfarce
    p.adicionar(1400, "chrome.exe", r"C:\Program Files\Google\Chrome\chrome.exe")
    p.adicionar(1500, "koboldcpp.exe", r"E:\motor\koboldcpp.exe")
    p.adicionar(1600, "", None)                                              # sem nome legível
    p.adicionar(2000, "python.exe", r"E:\python\python.exe")
    p.do_nomad = {2000}
    return p
