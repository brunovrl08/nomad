"""
Registro das ferramentas que JÁ estão implementadas.

O catálogo (catalogo.py) lista todas as ações que o porteiro sabe classificar;
aqui ficam só as que já podem ser executadas. Uma ação aprovada pelo porteiro
que ainda não tem executor devolve ao LLM "chega na Etapa N".

Cada executor recebe os argumentos JÁ NORMALIZADOS pelo porteiro e devolve um
texto (só leitura) ou um Resultado (texto + como desfazer).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from . import arquivos, mineradoras, processos, ransomware
from .arquivos import ErroFerramenta, Resultado
from .coleta import Coletor, coletor_padrao
from .lixeira import Lixeira, lixeira_padrao
from .quarentena import Quarentena

Executor = Callable[[Mapping[str, Any]], "str | Resultado"]


@dataclass
class Contexto:
    lixeira: Lixeira
    quarentena: Quarentena
    pasta_backups: Path                                    # cópias para desfazer "sobrescrever"
    verificar_destino: Callable[[str], str | None] | None = None   # porteiro, na hora de restaurar
    coletor: Coletor | None = None                         # processos (psutil + PowerShell)
    pastas_pessoais: dict[str, str] | None = None          # Área de Trabalho, Documentos... (ransomware)


def contexto_padrao(raiz: Path, pasta_pc: Path, pc_id: str, pc_nome: str,
                    verificar_destino: Callable[[str], str | None] | None = None,
                    pastas: dict[str, str] | None = None) -> Contexto:
    pessoais = {k: v for k, v in (pastas or {}).items() if k != "Pasta do usuário"}
    return Contexto(lixeira_padrao(Path(pasta_pc) / "lixeira_testes"),
                    Quarentena(Path(raiz) / "quarentena", pc_id, pc_nome),
                    Path(pasta_pc) / "desfazer", verificar_destino,
                    coletor_padrao(Path(pasta_pc) / "tmp"), pessoais)


def _exigir_coletor(ctx: Contexto) -> Coletor:
    if ctx.coletor is None:
        raise ErroFerramenta("as informações de processos não estão disponíveis (falta o psutil no Python do Nomad)")
    return ctx.coletor


def criar_executores(ctx: Contexto | None) -> dict[str, Executor]:
    executores: dict[str, Executor] = {
        "arquivos.listar": lambda a: arquivos.listar(a["pasta"]),
        "arquivos.ler": lambda a: arquivos.ler(a["caminho"], a.get("max_bytes")),
        "arquivos.buscar": lambda a: arquivos.buscar(a["pasta"], a["padrao"]),
        "arquivos.hash": lambda a: arquivos.hash_arquivo(a["caminho"], a.get("algoritmo")),
    }
    if ctx is None:
        return executores
    executores.update({
        "arquivos.criar_arquivo": lambda a: arquivos.criar_arquivo(a["caminho"], a["conteudo"]),
        "arquivos.criar_pasta": lambda a: arquivos.criar_pasta(a["caminho"]),
        "arquivos.mover": lambda a: arquivos.mover(a["origem"], a["destino"]),
        "arquivos.renomear": lambda a: arquivos.renomear(a["caminho"], a["novo_nome"]),
        "arquivos.sobrescrever": lambda a: arquivos.sobrescrever(a["caminho"], a["conteudo"], ctx.pasta_backups),
        "arquivos.apagar": lambda a: arquivos.apagar(list(a["caminhos"]), ctx.lixeira),
        "quarentena.isolar": lambda a: ctx.quarentena.isolar(list(a["caminhos"])),
        "quarentena.listar": lambda a: ctx.quarentena.listar(),
        "quarentena.ler": lambda a: ctx.quarentena.ler(a["id_item"], a.get("max_bytes")),
        "quarentena.restaurar": lambda a: ctx.quarentena.restaurar(a["id_item"], ctx.verificar_destino),
        "processos.listar": lambda a: processos.listar(_exigir_coletor(ctx), a.get("ordenar"), a.get("limite"),
                                                       a.get("filtro")),
        "processos.detalhes": lambda a: processos.detalhes(_exigir_coletor(ctx), a["pid"]),
        "processos.encerrar": lambda a: processos.encerrar(a["pid"]),
        "mineradoras.verificar": lambda a: mineradoras.verificar(_exigir_coletor(ctx), a.get("segundos")),
        "ransomware.verificar": lambda a: ransomware.verificar(
            ctx.coletor, {"Pasta escolhida": a["pasta"]} if a.get("pasta") else (ctx.pastas_pessoais or {}),
            a.get("horas")),
    })
    return executores


# Só leitura, sem contexto (o que existia antes da Etapa 6; usado quando as ferramentas que alteram não estão ligadas).
EXECUTORES = criar_executores(None)

# Ações que trazem conteúdo de fora para a conversa (nomes de arquivos, textos...).
TRAZEM_DADOS_EXTERNOS = frozenset({"arquivos.listar", "arquivos.ler", "arquivos.buscar", "quarentena.listar",
                                   "quarentena.ler",
                                   "processos.listar", "processos.detalhes", "mineradoras.verificar",
                                   "ransomware.verificar"})

ETAPA_POR_FERRAMENTA = {
    "arquivos": 6, "quarentena": 6, "processos": 7, "persistencia": 7, "configuracoes": 7, "diagnostico": 7,
    "foto": 8, "restauracao": 8, "antivirus": 10, "yara": 10, "virustotal": 10, "analise": 11,
    "relatorio": 12, "limpeza": 12, "programas": 7, "mineradoras": 7, "ransomware": 7,
}

__all__ = ["Contexto", "ErroFerramenta", "EXECUTORES", "ETAPA_POR_FERRAMENTA", "Resultado", "TRAZEM_DADOS_EXTERNOS",
           "contexto_padrao", "criar_executores"]
