"""
Contratos entre o porteiro e o sistema operacional.

O porteiro não chama o Windows diretamente: ele usa um objeto que segue as
interfaces abaixo. Na vida real é o SistemaWindows (sistema_windows.py); nos
testes é um simulador. Isso permite testar toda a lógica de classificação em
qualquer máquina, e testar a parte que toca o Windows separadamente.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Protocol

from .normalizacao import CaminhoTextual

VOLUME_REDE = "UNC"


@dataclass(frozen=True)
class Localizacao:
    """Onde um caminho REALMENTE está: volume + caminho dentro do volume.

    Comparar por volume (e não pela letra) resolve unidades com várias letras,
    pastas de montagem e 'subst'.
    """

    volume: str        # identificador estável do volume; VOLUME_REDE para caminhos de rede
    relativo: str      # caminho a partir da raiz do volume, sem barra inicial ("" = raiz)
    exibicao: str      # como mostrar ao usuário

    @property
    def partes(self) -> tuple[str, ...]:
        return tuple(p.casefold() for p in self.relativo.split("\\") if p)

    def _mesmo_volume(self, outra: "Localizacao") -> bool:
        return self.volume.casefold() == outra.volume.casefold()

    def igual_a(self, outra: "Localizacao") -> bool:
        return self._mesmo_volume(outra) and self.partes == outra.partes

    def dentro_de(self, base: "Localizacao") -> bool:
        """Verdadeiro se for a própria base ou algo dentro dela."""
        b = base.partes
        return self._mesmo_volume(base) and self.partes[: len(b)] == b

    def chave(self) -> tuple[str, tuple[str, ...]]:
        return (self.volume.casefold(), self.partes)


@dataclass(frozen=True)
class Resolucao:
    """Resultado de resolver um caminho no disco."""

    existe: bool
    eh_pasta: bool
    objeto: Localizacao                     # o próprio caminho (se for link, o link em si)
    destinos: tuple[Localizacao, ...]       # destino real + outros nomes do mesmo arquivo (hardlinks)
    eh_link: bool = False                   # o último componente é symlink/junction
    certo: bool = True                      # False se algo não pôde ser verificado
    avisos: tuple[str, ...] = ()
    identidade: tuple | None = None         # impressão do alvo, para detectar troca antes de executar


@dataclass(frozen=True)
class Contagem:
    itens: int
    completa: bool              # False se parou no limite de itens ou de tempo
    links_internos: int = 0     # links/junctions encontrados dentro (não seguidos)


@dataclass(frozen=True)
class PastasSistema:
    """Pastas que definem as zonas protegidas, já resolvidas para Localizacao."""

    windows: Localizacao
    programas: tuple[Localizacao, ...]       # Program Files, Program Files (x86), ProgramData
    usuarios: Localizacao                    # C:\Users
    perfil_atual: Localizacao
    outros_perfis: tuple[Localizacao, ...]   # perfis registrados fora de C:\Users
    defender: tuple[Localizacao, ...]
    nomad: Localizacao                       # raiz do HD do Nomad
    nomad_segredos: tuple[Localizacao, ...]  # ex.: config/ (chave da API do VirusTotal)
    volume_sistema: str


@dataclass(frozen=True)
class InfoProcesso:
    pid: int
    nome: str                    # "" se não foi possível ler
    executavel: str | None       # caminho completo; None se o Windows não deixou ler
    criado_em: float | None      # momento de criação (para detectar PID reutilizado)


class SistemaArquivos(Protocol):
    def variaveis(self) -> Mapping[str, str]:
        """Variáveis de ambiente CONFIÁVEIS (montadas pelas APIs, não pelo ambiente)."""

    def pastas(self) -> PastasSistema: ...

    def resolver(self, caminho: CaminhoTextual) -> Resolucao: ...

    def contar_itens(self, caminho: CaminhoTextual, limite: int) -> Contagem: ...


class SistemaProcessos(Protocol):
    def info(self, pid: int) -> InfoProcesso | None: ...

    def pids_do_nomad(self) -> frozenset[int]: ...
