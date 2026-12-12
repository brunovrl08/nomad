"""
Histórico das ações que mudaram algo, e o /desfazer.

- Cada ação executada que pode ser revertida entra em pcs/<id>/historico.jsonl
  com o que é preciso para desfazê-la.
- Ações feitas na mesma resposta da IA formam um "pedido" (grupo): dá para
  desfazer uma ação ou o pedido inteiro.
- Desfazer TAMBÉM passa pelo porteiro: a ação inversa é avaliada como se fosse
  uma proposta nova. Se o porteiro bloquear, não é desfeito.
- Antes de desfazer, confere se nada mudou desde a ação (ex.: o arquivo criado
  foi editado depois): se mudou, recusa em vez de estragar o trabalho do usuário.
"""
from __future__ import annotations

import json
import os
import shutil
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .ferramentas.arquivos import ErroFerramenta, _longo, sha256_arquivo
from .ferramentas.lixeira import ErroLixeira, Lixeira
from .idioma import T

TAMANHO_MAXIMO = 20 * 1024 * 1024


@dataclass
class Entrada:
    id: str
    data: str
    acao: str
    resumo: str
    desfazer: dict
    grupo: str
    desfeito: bool = False


class Historico:
    def __init__(self, arquivo: Path) -> None:
        self.arquivo = Path(arquivo)

    def _linhas(self) -> list[dict]:
        try:
            if self.arquivo.is_symlink() or self.arquivo.stat().st_size > TAMANHO_MAXIMO:
                return []
            texto = self.arquivo.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        saida = []
        for linha in texto.splitlines():
            try:
                item = json.loads(linha)
            except ValueError:
                continue
            if isinstance(item, dict):
                saida.append(item)
        return saida

    def _acrescentar(self, item: dict) -> None:
        if self.arquivo.is_symlink():
            return
        self.arquivo.parent.mkdir(parents=True, exist_ok=True)
        with open(self.arquivo, "a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")

    def registrar(self, acao: str, resumo: str, desfazer: dict, grupo: str) -> str:
        id_ = uuid.uuid4().hex[:10]
        try:
            self._acrescentar({"id": id_, "data": datetime.now().astimezone().isoformat(timespec="seconds"),
                               "acao": acao, "resumo": resumo, "desfazer": desfazer, "grupo": grupo})
        except OSError:
            pass
        return id_

    def marcar_desfeito(self, id_: str) -> None:
        try:
            self._acrescentar({"desfeito": id_, "data": datetime.now().astimezone().isoformat(timespec="seconds")})
        except OSError:
            pass

    def entradas(self) -> list[Entrada]:
        linhas = self._linhas()
        desfeitos = {l["desfeito"] for l in linhas if isinstance(l.get("desfeito"), str)}
        saida = []
        for l in linhas:
            if isinstance(l.get("id"), str) and isinstance(l.get("desfazer"), dict):
                saida.append(Entrada(l["id"], str(l.get("data", "")), str(l.get("acao", "")), str(l.get("resumo", "")),
                                     l["desfazer"], str(l.get("grupo", "")), l["id"] in desfeitos))
        return saida


# ---------------------------------------------------------------------------
# Desfazer
# ---------------------------------------------------------------------------
@dataclass
class Inverso:
    """O que desfazer uma entrada vai fazer: a proposta para o porteiro e a descrição."""
    descricao: str
    propostas: list[dict]                   # avaliadas pelo porteiro antes (todas precisam passar)
    executar: Callable[[], str]


def _proposta(acao: str, **argumentos: Any) -> dict:
    ferramenta, nome = acao.split(".")
    return {"ferramenta": ferramenta, "acao": nome, "argumentos": argumentos, "motivo": "desfazer uma ação do Nomad"}


def inverso(entrada: Entrada, lixeira: Lixeira, quarentena=None) -> Inverso:
    """Monta a ação inversa. Lança ErroFerramenta se não dá para desfazer."""
    d = entrada.desfazer
    tipo = d.get("tipo")

    if tipo == "mover":
        de, para = str(d["de"]), str(d["para"])

        def mover_de_volta() -> str:
            if not os.path.lexists(_longo(para)):
                raise ErroFerramenta(T("o item não está mais onde o Nomad o colocou", "the item is no longer where Nomad put it"))
            if os.path.lexists(_longo(de)):
                raise ErroFerramenta(T("já existe algo no local original", "something already exists at the original location"))
            from .ferramentas.arquivos import _mover_sem_sobrescrever
            _mover_sem_sobrescrever(para, de)
            return T(f"Voltou para {de}.", f"Moved back to {de}.")
        return Inverso(T(f"Mover de volta: {para} → {de}", f"Move back: {para} → {de}"),
                       [_proposta("arquivos.mover", origem=para, destino=de)], mover_de_volta)

    if tipo == "criar_arquivo":
        caminho, sha = str(d["caminho"]), str(d["sha256"])

        def apagar_criado() -> str:
            try:
                if sha256_arquivo(caminho) != sha:
                    raise ErroFerramenta(T("o arquivo foi alterado depois de criado; não será apagado",
                                           "the file was changed after it was created; it will not be deleted"))
            except OSError:
                raise ErroFerramenta(T("o arquivo não existe mais", "the file no longer exists")) from None
            lixeira.enviar(caminho)
            return T(f"{caminho} foi para a Lixeira.", f"{caminho} went to the Recycle Bin.")
        return Inverso(T(f"Mandar para a Lixeira o arquivo criado: {caminho}", f"Send the created file to the Recycle Bin: {caminho}"),
                       [_proposta("arquivos.apagar", caminhos=[caminho])], apagar_criado)

    if tipo == "criar_pasta":
        caminho = str(d["caminho"])

        def remover_pasta() -> str:
            try:
                os.rmdir(_longo(caminho))             # só funciona se estiver vazia
            except FileNotFoundError:
                raise ErroFerramenta(T("a pasta não existe mais", "the folder no longer exists")) from None
            except OSError:
                raise ErroFerramenta(T("a pasta não está vazia; não será removida",
                                       "the folder is not empty; it will not be removed")) from None
            return T(f"Pasta removida: {caminho}.", f"Folder removed: {caminho}.")
        return Inverso(T(f"Remover a pasta criada (se estiver vazia): {caminho}", f"Remove the created folder (if empty): {caminho}"),
                       [_proposta("arquivos.apagar", caminhos=[caminho])], remover_pasta)

    if tipo == "sobrescrever":
        caminho, backup, sha = str(d["caminho"]), Path(str(d["backup"])), str(d["sha256"])

        def voltar_conteudo() -> str:
            if not backup.is_file():
                raise ErroFerramenta(T("a cópia do conteúdo original não existe mais", "the copy of the original content is gone"))
            try:
                if sha256_arquivo(caminho) != sha:
                    raise ErroFerramenta(T("o arquivo foi alterado de novo depois; não será revertido",
                                           "the file was changed again afterwards; it will not be reverted"))
            except OSError:
                raise ErroFerramenta(T("o arquivo não existe mais", "the file no longer exists")) from None
            tmp = Path(_longo(caminho + ".nomad_tmp"))
            shutil.copyfile(backup, tmp)
            os.replace(tmp, _longo(caminho))
            return T(f"Conteúdo original de {caminho} restaurado.", f"Original content of {caminho} restored.")
        return Inverso(T(f"Voltar o conteúdo original de {caminho}", f"Restore the original content of {caminho}"),
                       [_proposta("arquivos.sobrescrever", caminho=caminho, conteudo="")], voltar_conteudo)

    if tipo == "apagar":
        itens = [i for i in d.get("itens", []) if isinstance(i, dict)]

        def tirar_da_lixeira() -> str:
            feitos, falhas = [], []
            for i in itens:
                try:
                    lixeira.restaurar(str(i["caminho"]), float(i["data"]))
                    feitos.append(str(i["caminho"]))
                except (ErroLixeira, OSError, KeyError, ValueError) as e:
                    falhas.append(f"{i.get('caminho')}: {e}")
            texto = T(f"{len(feitos)} item(ns) tirado(s) da Lixeira.", f"{len(feitos)} item(s) restored from the Recycle Bin.")
            if falhas:
                texto += "\n" + "\n".join(T("Não foi possível: ", "Could not: ") + f for f in falhas)
                if not feitos:
                    raise ErroFerramenta(texto)
            return texto
        caminhos = [str(i["caminho"]) for i in itens]
        return Inverso(T("Tirar da Lixeira: ", "Restore from the Recycle Bin: ") + ", ".join(caminhos),
                       [_proposta("arquivos.criar_pasta", caminho=c) for c in caminhos], tirar_da_lixeira)

    if tipo == "quarentena" and quarentena is not None:
        ids = [str(i) for i in d.get("ids", [])]
        itens = [quarentena.item(i) for i in ids]
        caminhos = [str(i["origem"]) for i in itens if i]

        def restaurar_todos() -> str:
            linhas = []
            for i in ids:
                linhas.append(quarentena.restaurar(i, None).texto)       # o porteiro já avaliou as propostas
            return "\n".join(linhas)
        return Inverso(T("Tirar da quarentena: ", "Take out of quarantine: ") + ", ".join(caminhos),
                       [_proposta("arquivos.criar_pasta", caminho=c) for c in caminhos], restaurar_todos)

    if tipo == "restaurado" and quarentena is not None:
        caminho = str(d["caminho"])
        return Inverso(T(f"Colocar de novo em quarentena: {caminho}", f"Put back in quarantine: {caminho}"),
                       [_proposta("quarentena.isolar", caminhos=[caminho])],
                       lambda: quarentena.isolar([caminho]).texto)

    raise ErroFerramenta(T("esta ação não pode ser desfeita", "this action cannot be undone"))
