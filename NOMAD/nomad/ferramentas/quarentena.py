"""
Quarentena do Nomad (pasta quarentena/ do HD).

- Isolar: o arquivo vai para quarentena/ com a extensão trocada
  (virus.exe → <id>_virus.exe.nomad_q), fica somente-leitura e entra no
  índice (quarentena/indice.json) com origem, PC, SHA-256, tamanho e data.
  Com a extensão trocada, ninguém abre o arquivo com dois cliques por engano.
- Restaurar: só no MESMO PC de onde saiu, só se o local original estiver
  livre (nada é sobrescrito), só se o porteiro permitir criar algo ali e só
  se o arquivo continuar com o mesmo SHA-256 do momento em que foi isolado.
- Nada aqui executa, abre ou importa o arquivo isolado: só move bytes.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable

from ..normalizacao import texto_seguro
from .arquivos import ErroFerramenta, Resultado, _longo, _sem_fluxo

EXTENSAO = ".nomad_q"
TAMANHO_MAXIMO_INDICE = 20 * 1024 * 1024


def _sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def _gravavel(p: Path) -> None:
    try:
        os.chmod(p, stat.S_IREAD | stat.S_IWRITE)
    except OSError:
        pass


class Quarentena:
    def __init__(self, pasta: Path, pc_id: str, pc_nome: str) -> None:
        self.pasta = Path(pasta)
        self.indice = self.pasta / "indice.json"
        self.pc_id, self.pc_nome = pc_id, pc_nome

    # ------------------------------------------------------------ índice --
    def itens(self) -> list[dict]:
        try:
            if self.indice.is_symlink() or self.indice.stat().st_size > TAMANHO_MAXIMO_INDICE:
                return []
            dados = json.loads(self.indice.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [i for i in dados if isinstance(i, dict) and isinstance(i.get("id"), str)] \
            if isinstance(dados, list) else []

    def _gravar(self, itens: list[dict]) -> None:
        if self.pasta.is_symlink() or self.indice.is_symlink():
            raise ErroFerramenta("a pasta da quarentena foi trocada por um link")
        self.pasta.mkdir(parents=True, exist_ok=True)
        tmp = self.indice.with_name("indice.json.tmp")
        tmp.write_text(json.dumps(itens, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.indice)

    def item(self, id_item: str) -> dict | None:
        id_item = (id_item or "").strip().lower()
        return next((i for i in self.itens() if i["id"] == id_item), None)

    # ------------------------------------------------------------ isolar --
    def isolar(self, caminhos: list[str]) -> Resultado:
        itens = self.itens()
        feitos, falhas = [], []
        for c in caminhos:
            try:
                feitos.append(self._isolar_um(c, itens))
            except ErroFerramenta as e:
                falhas.append(f"{c}: {e}")
        if feitos:
            self._gravar(itens)
        linhas = [f"{len(feitos)} arquivo(s) colocado(s) em quarentena."]
        linhas += [f"  [{i['id']}] {i['origem']} (SHA-256 {i['sha256'][:16]}...)" for i in feitos]
        linhas += [f"Não foi possível: {f}" for f in falhas]
        return Resultado("\n".join(linhas), {"tipo": "quarentena", "ids": [i["id"] for i in feitos]} if feitos else None)

    def _isolar_um(self, caminho: str, itens: list[dict]) -> dict:
        _sem_fluxo(caminho)
        origem = Path(_longo(caminho))
        if origem.is_symlink() or not origem.is_file():
            raise ErroFerramenta("só arquivos podem ir para a quarentena (pastas: isole os arquivos de dentro)")
        if self.pasta.is_symlink():
            raise ErroFerramenta("a pasta da quarentena foi trocada por um link")
        self.pasta.mkdir(parents=True, exist_ok=True)
        try:
            sha = _sha256(origem)
            tamanho = origem.stat().st_size
        except OSError as e:
            raise ErroFerramenta(f"não foi possível ler o arquivo ({e.strerror or e})") from None
        id_item = uuid.uuid4().hex[:12]
        nome_seguro = re.sub(r"[^\w.\-]", "_", origem.name)[:100] or "arquivo"
        destino = self.pasta / f"{id_item}_{nome_seguro}{EXTENSAO}"
        try:
            try:
                os.rename(origem, destino)
            except OSError as e:
                if not (getattr(e, "winerror", None) == 17 or e.errno == 18):   # outra unidade: copia e confere
                    raise
                shutil.copyfile(origem, destino)
                if _sha256(destino) != sha:
                    destino.unlink()
                    raise ErroFerramenta("a cópia para a quarentena não conferiu; o arquivo ficou onde estava")
                _gravavel(origem)
                origem.unlink()
            os.chmod(destino, stat.S_IREAD)
        except ErroFerramenta:
            raise
        except OSError as e:
            raise ErroFerramenta(f"não foi possível mover para a quarentena ({e.strerror or e}); "
                                 "se estiver em uso, o programa precisa ser encerrado antes") from None
        registro = {"id": id_item, "origem": caminho, "arquivo": destino.name, "sha256": sha, "tamanho": tamanho,
                    "pc_id": self.pc_id, "pc_nome": self.pc_nome,
                    "data": datetime.now().astimezone().isoformat(timespec="seconds"), "estado": "isolado"}
        itens.append(registro)
        return registro

    # ------------------------------------------------------------ listar --
    def listar(self) -> str:
        itens = [i for i in self.itens() if i.get("estado") == "isolado"]
        if not itens:
            return "A quarentena está vazia."
        linhas = [f"{len(itens)} arquivo(s) em quarentena:"]
        for i in itens:
            outro = "" if i.get("pc_id") == self.pc_id else f" · isolado em OUTRO PC ({texto_seguro(str(i.get('pc_nome')), 40)})"
            linhas.append(f"  [{i['id']}] {texto_seguro(str(i.get('origem')), 300)} · {i.get('data', '?')[:16]}"
                          f" · {i.get('tamanho', 0)} bytes{outro}")
        return "\n".join(linhas)

    # --------------------------------------------------------- restaurar --
    def restaurar(self, id_item: str, verificar_destino: Callable[[str], str | None] | None) -> Resultado:
        """`verificar_destino(caminho)` devolve um motivo de recusa (porteiro) ou None."""
        itens = self.itens()
        alvo = next((i for i in itens if i["id"] == (id_item or "").strip().lower()), None)
        if alvo is None or alvo.get("estado") != "isolado":
            raise ErroFerramenta("esse item não está na quarentena")
        if alvo.get("pc_id") != self.pc_id:
            raise ErroFerramenta(f"esse arquivo foi isolado em outro PC ({alvo.get('pc_nome')}) e só pode ser "
                                 "restaurado nele")
        origem = str(alvo["origem"])
        _sem_fluxo(origem)
        if verificar_destino is not None:
            recusa = verificar_destino(origem)
            if recusa:
                raise ErroFerramenta(f"o porteiro não permite restaurar nesse local: {recusa}")
        destino = Path(_longo(origem))
        if os.path.lexists(destino):
            raise ErroFerramenta("já existe algo no local original (o Nomad não sobrescreve)")
        if not destino.parent.is_dir():
            raise ErroFerramenta("a pasta original não existe mais")
        guardado = self.pasta / str(alvo["arquivo"])
        if guardado.is_symlink() or not guardado.is_file() or _sha256(guardado) != alvo["sha256"]:
            raise ErroFerramenta("o arquivo da quarentena sumiu ou foi alterado; não será restaurado")
        try:
            _gravavel(guardado)
            try:
                os.rename(guardado, destino)
            except OSError as e:
                if not (getattr(e, "winerror", None) == 17 or e.errno == 18):
                    raise
                shutil.copyfile(guardado, destino)
                guardado.unlink()
        except OSError as e:
            os.chmod(guardado, stat.S_IREAD) if guardado.exists() else None
            raise ErroFerramenta(f"não foi possível restaurar ({e.strerror or e})") from None
        alvo["estado"] = "restaurado"
        alvo["restaurado_em"] = datetime.now().astimezone().isoformat(timespec="seconds")
        self._gravar(itens)
        return Resultado(f"Restaurado da quarentena: {origem}.", {"tipo": "restaurado", "caminho": origem})

    # ------------------------------------------------------------ apagar --
    def apagar(self, id_item: str, lixeira) -> Resultado:
        """Manda o arquivo isolado (ainda com a extensão .nomad_q) para a Lixeira do Windows.

        Só pelo usuário (comando /quarentena apagar ou a aba Quarentena), nunca pela IA. O arquivo
        continua com a extensão trocada na Lixeira, então não abre com dois cliques. O Nomad não
        desfaz isso: quem quiser de volta usa a Lixeira do Windows.
        """
        itens = self.itens()
        alvo = next((i for i in itens if i["id"] == (id_item or "").strip().lower()), None)
        if alvo is None or alvo.get("estado") != "isolado":
            raise ErroFerramenta("esse item não está na quarentena")
        if alvo.get("pc_id") != self.pc_id:
            raise ErroFerramenta(f"esse arquivo foi isolado em outro PC ({alvo.get('pc_nome')}) e só pode ser "
                                 "apagado nele")
        nome = Path(str(alvo.get("arquivo", ""))).name
        guardado = self.pasta / nome
        if not nome.endswith(EXTENSAO) or guardado.is_symlink() or not guardado.is_file():
            raise ErroFerramenta("o arquivo da quarentena sumiu; nada foi apagado")
        try:
            _gravavel(guardado)
            lixeira.enviar(str(guardado))
        except Exception as e:  # noqa: BLE001 — Lixeira indisponível, arquivo em uso...
            if guardado.exists():
                try:
                    os.chmod(guardado, stat.S_IREAD)
                except OSError:
                    pass
            raise ErroFerramenta(f"não foi possível mandar para a Lixeira ({e})") from None
        alvo["estado"] = "apagado"
        alvo["apagado_em"] = datetime.now().astimezone().isoformat(timespec="seconds")
        self._gravar(itens)
        return Resultado(f"Apagado da quarentena (foi para a Lixeira do Windows): {alvo.get('origem')}.", None)
