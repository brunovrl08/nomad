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
from pathlib import Path, PureWindowsPath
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

    def resolver(self, texto: str) -> str:
        """Id de um item ou de uma pasta isolada a partir do id OU do nome ("Projeto Romeo", "a.txt").

        A IA (e o usuário) falam pelo nome; o índice guarda ids. Nome repetido → erro com as opções.
        """
        chave = (texto or "").strip().lower()
        isolados = [i for i in self.itens() if i.get("estado") == "isolado"]
        if any(i["id"] == chave or i.get("grupo_pasta") == chave for i in isolados):
            return chave
        from ..localizar import normalizar
        alvo = normalizar(texto)
        grupos = {i["grupo_pasta"]: i.get("pasta") for i in isolados
                  if i.get("grupo_pasta") and normalizar(PureWindowsPath(str(i.get("pasta"))).name) == alvo}
        arquivos = {i["id"]: i.get("origem") for i in isolados
                    if normalizar(PureWindowsPath(str(i.get("origem"))).name) == alvo
                    or normalizar(PureWindowsPath(str(i.get("origem"))).stem) == alvo}
        achados = {**grupos, **arquivos}
        if len(achados) == 1:
            return next(iter(achados))
        if len(achados) > 1:
            opcoes = "; ".join(f"{k} ({texto_seguro(str(v), 120)})" for k, v in list(achados.items())[:6])
            raise ErroFerramenta(f"há mais de um item com esse nome na quarentena: {opcoes}. Use o id.")
        return chave

    def item(self, id_item: str) -> dict | None:
        id_item = (id_item or "").strip().lower()
        return next((i for i in self.itens() if i["id"] == id_item), None)

    # ------------------------------------------------------------ isolar --
    def isolar(self, caminhos: list[str]) -> Resultado:
        """Arquivos ou pastas. Numa pasta, cada arquivo de dentro é isolado (com a pasta anotada) e as
        pastas que ficarem vazias são removidas; restaurar a pasta recria tudo no lugar."""
        itens = self.itens()
        feitos, falhas = [], []
        for c in caminhos:
            try:
                if os.path.isdir(_longo(c)) and not os.path.islink(_longo(c)) and not _juncao(c):
                    novos, erros = self._isolar_pasta(c, itens)
                    feitos += novos
                    falhas += erros
                else:
                    feitos.append(self._isolar_um(c, itens))
            except ErroFerramenta as e:
                falhas.append(f"{c}: {e}")
        if feitos:
            self._gravar(itens)
        linhas = [f"{len(feitos)} arquivo(s) colocado(s) em quarentena."]
        linhas += [f"  [{i['id']}] {i['origem']} (SHA-256 {i['sha256'][:16]}...)" for i in feitos]
        linhas += [f"Não foi possível: {f}" for f in falhas]
        return Resultado("\n".join(linhas), {"tipo": "quarentena", "ids": [i["id"] for i in feitos]} if feitos else None)

    def _isolar_pasta(self, pasta: str, itens: list[dict]) -> tuple[list[dict], list[str]]:
        raiz = Path(_longo(pasta))
        arquivos_dentro: list[str] = []
        ignorados: list[str] = []
        for atual, subpastas, nomes in os.walk(raiz, followlinks=False):
            # links e junctions dentro da pasta não são seguidos nem movidos
            for sp in list(subpastas):
                caminho_sp = os.path.join(atual, sp)
                if os.path.islink(caminho_sp) or _juncao(caminho_sp):
                    subpastas.remove(sp)
                    ignorados.append(f"{_curto(caminho_sp)}: link ou junction (não foi seguido)")
            for n in nomes:
                arquivos_dentro.append(_curto(os.path.join(atual, n)))
                if len(arquivos_dentro) > MAXIMO_ARQUIVOS_PASTA:
                    raise ErroFerramenta(f"a pasta tem mais de {MAXIMO_ARQUIVOS_PASTA} arquivos; isole partes dela")
        if not arquivos_dentro:
            raise ErroFerramenta("a pasta está vazia; não há o que isolar")
        grupo = uuid.uuid4().hex[:12]
        feitos, falhas = [], list(ignorados)
        for arq in arquivos_dentro:
            try:
                registro = self._isolar_um(arq, itens)
            except ErroFerramenta as e:
                falhas.append(f"{arq}: {e}")
                continue
            registro["pasta"] = pasta
            registro["grupo_pasta"] = grupo
            feitos.append(registro)
        # tira as pastas que ficaram vazias (de baixo para cima); se sobrou algo, a pasta fica
        for atual, _subpastas, _nomes in sorted(os.walk(raiz, followlinks=False), key=lambda t: -len(t[0])):
            try:
                if not os.path.islink(atual) and not _juncao(atual):
                    os.rmdir(atual)
            except OSError:
                pass
        return feitos, falhas

    def _isolar_um(self, caminho: str, itens: list[dict]) -> dict:
        _sem_fluxo(caminho)
        origem = Path(_longo(caminho))
        if not os.path.lexists(origem):
            raise ErroFerramenta("não existe (confira o caminho)")
        if origem.is_symlink() or not origem.is_file():
            raise ErroFerramenta("só arquivos e pastas comuns podem ir para a quarentena (links não)")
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
        pastas: dict[str, list[dict]] = {}
        for i in itens:
            if i.get("grupo_pasta"):
                pastas.setdefault(str(i["grupo_pasta"]), []).append(i)
        for grupo, lista in pastas.items():
            linhas.append(f"  [{grupo}] PASTA {texto_seguro(str(lista[0].get('pasta')), 300)} · {len(lista)} "
                          f"arquivo(s) · {lista[0].get('data', '?')[:16]} (restaure ou apague a pasta inteira por "
                          "este id; quarentena.ler com este id lê todos os arquivos dela)")
            for i in lista:
                linhas.append(f"      [{i['id']}] {texto_seguro(Path(str(i.get('origem'))).name, 200)} · "
                              f"{i.get('tamanho', 0)} bytes")
        for i in itens:
            if i.get("grupo_pasta"):
                continue
            outro = "" if i.get("pc_id") == self.pc_id else f" · isolado em OUTRO PC ({texto_seguro(str(i.get('pc_nome')), 40)})"
            linhas.append(f"  [{i['id']}] {texto_seguro(str(i.get('origem')), 300)} · {i.get('data', '?')[:16]}"
                          f" · {i.get('tamanho', 0)} bytes{outro}")
        return "\n".join(linhas)

    # --------------------------------------------------------------- ler --
    def ler(self, id_item: str, max_bytes: int | None = None) -> str:
        """Lê um arquivo isolado (só bytes, nada é executado), depois de conferir que não foi mexido.
        Com o id de uma PASTA isolada, lê os arquivos dela (até MAXIMO_LEITURA_PASTA). Aceita também o nome."""
        chave = self.resolver(id_item)
        grupo = [i for i in self.itens() if i.get("grupo_pasta") == chave and i.get("estado") == "isolado"]
        if grupo:
            partes = [f"Pasta isolada {texto_seguro(str(grupo[0].get('pasta')), 300)}: {len(grupo)} arquivo(s)."]
            limite = min(max_bytes or 20_000, 20_000)
            for i in grupo[:MAXIMO_LEITURA_PASTA]:
                try:
                    partes.append(f"\n===== [{i['id']}] {texto_seguro(Path(str(i.get('origem'))).name, 200)} =====\n"
                                  + self._ler_um(str(i["id"]), limite).split("\n", 1)[-1])
                except ErroFerramenta as e:
                    partes.append(f"\n===== [{i['id']}] não lido: {e} =====")
            if len(grupo) > MAXIMO_LEITURA_PASTA:
                partes.append(f"\n(mais {len(grupo) - MAXIMO_LEITURA_PASTA} arquivo(s): leia pelo id de cada um)")
            return partes[0] + "\n" + "\n".join(partes[1:])
        return self._ler_um(chave, max_bytes)

    def _ler_um(self, id_item: str, max_bytes: int | None = None) -> str:
        from .arquivos import ler as ler_arquivo
        alvo = self.item((id_item or "").strip().lower())
        if alvo is None or alvo.get("estado") != "isolado":
            raise ErroFerramenta("esse item não está na quarentena (use quarentena.listar para ver os ids)")
        nome = Path(str(alvo.get("arquivo", ""))).name
        guardado = self.pasta / nome
        if not nome.endswith(EXTENSAO) or guardado.is_symlink() or not guardado.is_file():
            raise ErroFerramenta("o arquivo da quarentena sumiu")
        try:
            if _sha256(guardado) != alvo.get("sha256"):
                raise ErroFerramenta("o arquivo da quarentena foi alterado depois de isolado; não será lido")
        except OSError as e:
            raise ErroFerramenta(f"não foi possível ler ({e.strerror or e})") from None
        return f"Arquivo isolado (original: {texto_seguro(str(alvo.get('origem')), 300)}). " + \
            ler_arquivo(str(guardado), max_bytes)

    # --------------------------------------------------------- restaurar --
    def restaurar(self, id_item: str, verificar_destino: Callable[[str], str | None] | None) -> Resultado:
        """`verificar_destino(caminho)` devolve um motivo de recusa (porteiro) ou None.

        `id_item` pode ser o de um arquivo ou o de uma PASTA isolada inteira (grupo_pasta), ou o nome.
        """
        chave = self.resolver(id_item)
        grupo = [i for i in self.itens() if i.get("grupo_pasta") == chave and i.get("estado") == "isolado"]
        if grupo:
            pasta = str(grupo[0].get("pasta"))
            if verificar_destino is not None:
                recusa = verificar_destino(pasta)
                if recusa:
                    raise ErroFerramenta(f"o porteiro não permite restaurar nesse local: {recusa}")
            linhas, erros = [], []
            for i in grupo:
                try:
                    linhas.append(self._restaurar_um(str(i["id"]), verificar_destino).texto)
                except ErroFerramenta as e:
                    erros.append(f"{i.get('origem')}: {e}")
            if not linhas:
                raise ErroFerramenta("nenhum arquivo da pasta pôde ser restaurado: " + "; ".join(erros[:5]))
            texto = f"Pasta restaurada da quarentena: {pasta} ({len(linhas)} arquivo(s))."
            if erros:
                texto += "\nNão foi possível: " + "; ".join(erros[:10])
            return Resultado(texto, {"tipo": "restaurado", "caminho": pasta})
        return self._restaurar_um(chave, verificar_destino)

    def _restaurar_um(self, id_item: str, verificar_destino: Callable[[str], str | None] | None) -> Resultado:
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
            pasta_isolada = alvo.get("pasta")
            # arquivo que veio de uma pasta isolada inteira: recria as pastas dela (só dentro dela)
            if pasta_isolada and _dentro(origem, str(pasta_isolada)):
                try:
                    destino.parent.mkdir(parents=True, exist_ok=True)
                except OSError as e:
                    raise ErroFerramenta(f"não foi possível recriar a pasta original ({e.strerror or e})") from None
            else:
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
        texto = f"Restaurado da quarentena: {origem}."
        grupo = alvo.get("grupo_pasta")
        if grupo:
            faltam = sum(1 for i in itens if i.get("grupo_pasta") == grupo and i.get("estado") == "isolado")
            if faltam:
                texto += (f" Só este arquivo voltou: ainda há {faltam} arquivo(s) da pasta {alvo.get('pasta')} na "
                          f"quarentena. Para devolver a pasta inteira, use o id da PASTA: {grupo}.")
        return Resultado(texto, {"tipo": "restaurado", "caminho": origem})

    # ------------------------------------------------------------ apagar --
    def apagar(self, id_item: str, lixeira) -> Resultado:
        """Manda o arquivo isolado (ainda com a extensão .nomad_q) para a Lixeira do Windows.

        Só pelo usuário (comando /quarentena apagar ou a aba Quarentena), nunca pela IA. O arquivo
        continua com a extensão trocada na Lixeira, então não abre com dois cliques. O Nomad não
        desfaz isso: quem quiser de volta usa a Lixeira do Windows.
        """
        chave = self.resolver(id_item)
        grupo = [i for i in self.itens() if i.get("grupo_pasta") == chave and i.get("estado") == "isolado"]
        if grupo:
            feitos = [self.apagar(str(i["id"]), lixeira) for i in grupo]
            return Resultado(f"Apagada da quarentena a pasta {grupo[0].get('pasta')} ({len(feitos)} arquivo(s) "
                             "foram para a Lixeira do Windows).", None)
        itens = self.itens()
        alvo = next((i for i in itens if i["id"] == chave), None)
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


MAXIMO_ARQUIVOS_PASTA = 2000
MAXIMO_LEITURA_PASTA = 10          # quarentena.ler com o id de uma pasta: lê até 10 arquivos


def _curto(caminho: str) -> str:
    """Tira o prefixo de caminho longo (o índice guarda o caminho como o usuário vê)."""
    return caminho[4:] if caminho.startswith("\\\\?\\") else caminho


def _juncao(caminho: str) -> bool:
    try:
        return bool(getattr(os.path, "isjunction", lambda _c: False)(_longo(caminho)))
    except OSError:
        return False


def _dentro(caminho: str, pasta: str) -> bool:
    a = os.path.normcase(os.path.normpath(caminho))
    b = os.path.normcase(os.path.normpath(pasta))
    return a.startswith(b.rstrip("\\/") + os.sep)
