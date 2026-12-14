"""
Zonas de alvo e a matriz efeito × zona → nível.

A matriz é o coração da decisão para caminhos. Ela fica em código e não pode
ser alterada pelo regras.json (que só consegue ADICIONAR zonas mais restritas).
"""
from __future__ import annotations

from enum import Enum
from types import MappingProxyType
from typing import Iterable, Mapping

from .catalogo import Efeito, Nivel
from .sistema import VOLUME_REDE, Localizacao, PastasSistema


class Zona(str, Enum):
    NOMAD_SEGREDO = "nomad_segredo"   # ex.: config/ com a chave do VirusTotal: nem leitura
    NOMAD = "nomad"                   # HD do Nomad: código, logs, manifesto, quarentena
    CRITICO = "critico"               # Windows, boot, raízes, pastas inteiras de sistema/perfil
    DESCONHECIDA = "desconhecida"     # não foi possível verificar o caminho
    REDE = "rede"                     # caminho de rede
    PROGRAMAS = "programas"           # conteúdo de Program Files / ProgramData / raiz do C:
    OUTRO_USUARIO = "outro_usuario"   # conteúdo do perfil de outro usuário
    COMUM = "comum"                   # todo o resto


L, C, B = Nivel.LIVRE, Nivel.CONFIRMACAO, Nivel.BLOQUEADO

# Pasta solta na raiz do C: (ex.: C:\NOMAD): pede confirmação como Programas, mas o usuário
# comum consegue gravar ali, então NÃO quer dizer "precisa de administrador".
MOTIVO_RAIZ_DO_SISTEMA = "pasta na raiz do disco do sistema"
E = Efeito

MATRIZ: Mapping[Zona, Mapping[Efeito, Nivel]] = MappingProxyType({
    #                     LER       CRIAR       MODIFICAR       REMOVER
    Zona.NOMAD_SEGREDO: {E.LER: B, E.CRIAR: B, E.MODIFICAR: B, E.REMOVER: B},
    Zona.NOMAD:         {E.LER: L, E.CRIAR: B, E.MODIFICAR: B, E.REMOVER: B},
    Zona.CRITICO:       {E.LER: L, E.CRIAR: B, E.MODIFICAR: B, E.REMOVER: B},
    Zona.DESCONHECIDA:  {E.LER: C, E.CRIAR: B, E.MODIFICAR: B, E.REMOVER: B},
    Zona.REDE:          {E.LER: C, E.CRIAR: B, E.MODIFICAR: B, E.REMOVER: B},
    Zona.PROGRAMAS:     {E.LER: L, E.CRIAR: C, E.MODIFICAR: C, E.REMOVER: C},
    Zona.OUTRO_USUARIO: {E.LER: L, E.CRIAR: C, E.MODIFICAR: C, E.REMOVER: C},
    Zona.COMUM:         {E.LER: L, E.CRIAR: L, E.MODIFICAR: C, E.REMOVER: C},
})

# Itens na raiz de QUALQUER unidade que nunca podem ser alterados.
NOMES_CRITICOS_NA_RAIZ = frozenset(n.casefold() for n in (
    "boot", "efi", "bootmgr", "bootnxt", "bootsect.bak", "recovery",
    "system volume information", "$recycle.bin", "pagefile.sys", "hiberfil.sys",
    "swapfile.sys", "config.msi", "documents and settings",
))

# Zonas que o regras.json pode adicionar (nunca COMUM, que seria afrouxar).
ZONAS_EXTRAS_PERMITIDAS = frozenset({Zona.CRITICO, Zona.PROGRAMAS, Zona.OUTRO_USUARIO})


def nivel_da_matriz(zona: Zona, efeito: Efeito) -> Nivel:
    # Efeito fora de LER/CRIAR/MODIFICAR/REMOVER não deveria chegar aqui;
    # se chegar, a resposta é a mais restrita.
    return MATRIZ[zona].get(efeito, Nivel.BLOQUEADO)


def classificar_localizacao(
    loc: Localizacao,
    pastas: PastasSistema,
    extras: Iterable[tuple[Localizacao, Zona]] = (),
) -> list[tuple[Zona, str]]:
    """Devolve TODAS as zonas que se aplicam, cada uma com o motivo em português."""
    if loc.volume == VOLUME_REDE:
        return [(Zona.REDE, "caminho de rede")]

    zonas: list[tuple[Zona, str]] = []
    partes = loc.partes

    # HD do Nomad
    if loc.dentro_de(pastas.nomad):
        if any(loc.dentro_de(s) for s in pastas.nomad_segredos):
            zonas.append((Zona.NOMAD_SEGREDO, "configuração privada do Nomad"))
        else:
            zonas.append((Zona.NOMAD, "arquivos do próprio Nomad"))

    # Raiz da unidade e itens críticos na raiz
    if not partes:
        zonas.append((Zona.CRITICO, "raiz de uma unidade"))
    elif partes[0] in NOMES_CRITICOS_NA_RAIZ or partes[0].startswith("$"):
        zonas.append((Zona.CRITICO, f"item de sistema na raiz da unidade ({partes[0]})"))

    # Windows e Defender
    if loc.dentro_de(pastas.windows):
        zonas.append((Zona.CRITICO, "pasta do Windows"))
    if any(loc.dentro_de(d) for d in pastas.defender):
        zonas.append((Zona.CRITICO, "arquivos do Windows Defender"))

    # Program Files / ProgramData
    for base in pastas.programas:
        if loc.igual_a(base):
            zonas.append((Zona.CRITICO, "pasta de programas inteira"))
        elif loc.dentro_de(base):
            zonas.append((Zona.PROGRAMAS, "pasta de programas"))

    # Perfis de usuário
    dentro_do_meu_perfil = loc.dentro_de(pastas.perfil_atual)
    if loc.igual_a(pastas.usuarios):
        zonas.append((Zona.CRITICO, "pasta que guarda todos os perfis de usuário"))
    elif loc.dentro_de(pastas.usuarios):
        if len(partes) == len(pastas.usuarios.partes) + 1:
            zonas.append((Zona.CRITICO, "pasta de perfil inteira de um usuário"))
        elif not dentro_do_meu_perfil:
            zonas.append((Zona.OUTRO_USUARIO, "arquivos de outro usuário do Windows"))
    if loc.igual_a(pastas.perfil_atual):
        zonas.append((Zona.CRITICO, "pasta de perfil inteira de um usuário"))
    for perfil in pastas.outros_perfis:
        if loc.igual_a(perfil):
            zonas.append((Zona.CRITICO, "pasta de perfil inteira de um usuário"))
        elif loc.dentro_de(perfil) and not dentro_do_meu_perfil:
            zonas.append((Zona.OUTRO_USUARIO, "arquivos de outro usuário do Windows"))

    # Zonas adicionadas pelo dono no regras.json
    for base, zona in extras:
        if loc.dentro_de(base):
            zonas.append((zona, "protegido pelo regras.json"))

    # Pastas soltas na raiz do disco do sistema (ex.: C:\Python312): pede confirmação.
    if (not zonas and partes and loc.volume.casefold() == pastas.volume_sistema.casefold()
            and not dentro_do_meu_perfil):
        zonas.append((Zona.PROGRAMAS, MOTIVO_RAIZ_DO_SISTEMA))

    if not zonas:
        zonas.append((Zona.COMUM, "área comum"))
    return zonas
