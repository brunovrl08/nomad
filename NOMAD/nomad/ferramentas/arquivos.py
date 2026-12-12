"""
Ferramentas de arquivos: listar, buscar, ler, hash, criar, mover, renomear,
sobrescrever e apagar (sempre pela Lixeira).

Regras:
- Só rodam depois que o porteiro aprovou, e usam os caminhos já normalizados
  por ele (nunca o texto cru que o LLM escreveu).
- Nunca seguem links ao listar, nunca executam nem "abrem" arquivos: só leem bytes.
- Tudo que sai daqui (nomes de arquivos, conteúdo) é DADO NÃO CONFIÁVEL e o
  cérebro entrega ao LLM dentro de delimitadores.
- NADA sobrescreve por acidente: criar e mover recusam se o destino existe;
  só "sobrescrever" troca conteúdo, e guarda uma cópia do original para o /desfazer.
- Cada ação que altera algo devolve o necessário para ser desfeita.
"""
from __future__ import annotations

import fnmatch
import hashlib
import os
import shutil
import stat
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..normalizacao import texto_seguro
from .lixeira import ErroLixeira, Lixeira

MAX_ITENS_LISTAGEM = 200
LEITURA_PADRAO = 20_000
LEITURA_MAXIMA = 200_000


MAX_RESULTADOS_BUSCA = 100
MAX_ENTRADAS_BUSCA = 200_000
TEMPO_MAXIMO_BUSCA = 20.0
MAX_BACKUP_SOBRESCREVER = 50 * 1024 * 1024


class ErroFerramenta(Exception):
    pass


@dataclass
class Resultado:
    """O que a ferramenta devolve: o texto para a IA e, se mudou algo, como desfazer."""
    texto: str
    desfazer: dict | None = None


def _longo(caminho: str) -> str:
    if os.name == "nt" and len(caminho) > 240 and not caminho.startswith("\\\\"):
        return "\\\\?\\" + caminho
    return caminho


def _tamanho(n: int) -> str:
    for unidade in ("B", "KB", "MB", "GB"):
        if n < 1024 or unidade == "GB":
            return f"{n:.0f} {unidade}" if unidade == "B" else f"{n:.1f} {unidade}"
        n /= 1024
    return f"{n} B"  # pragma: no cover


def listar(pasta: str) -> str:
    try:
        with os.scandir(_longo(pasta)) as it:
            entradas = list(it)
    except FileNotFoundError:
        raise ErroFerramenta("a pasta não existe") from None
    except NotADirectoryError:
        raise ErroFerramenta("isso é um arquivo, não uma pasta") from None
    except PermissionError:
        raise ErroFerramenta("sem permissão para listar essa pasta") from None
    except OSError as e:
        raise ErroFerramenta(f"não foi possível listar ({e.strerror or e})") from None

    linhas = []
    pastas = arquivos = 0
    for e in sorted(entradas, key=lambda x: x.name.casefold())[:MAX_ITENS_LISTAGEM]:
        try:
            st = e.stat(follow_symlinks=False)
            eh_link = e.is_symlink() or bool(getattr(e, "is_junction", lambda: False)())
        except OSError:
            linhas.append(f"[?]      {texto_seguro(e.name, 200)}  (sem acesso)")
            continue
        data = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
        atributos = getattr(st, "st_file_attributes", 0)
        marcas = (" [oculto]" if atributos & 0x2 else "") + (" [sistema]" if atributos & 0x4 else "")
        if eh_link:
            tipo = "[link]   "
        elif stat.S_ISDIR(st.st_mode):
            tipo, pastas = "[pasta]  ", pastas + 1
        else:
            tipo, arquivos = "[arquivo]", arquivos + 1
        tamanho = "" if stat.S_ISDIR(st.st_mode) else _tamanho(st.st_size)
        linhas.append(f"{tipo} {texto_seguro(e.name, 200)}  {tamanho}  {data}{marcas}")
    resumo = f"{len(entradas)} item(ns): {pastas} pasta(s), {arquivos} arquivo(s)"
    if len(entradas) > MAX_ITENS_LISTAGEM:
        resumo += f" (mostrando os primeiros {MAX_ITENS_LISTAGEM})"
    return resumo + ("\n" + "\n".join(linhas) if linhas else "")


def _parece_binario(dados: bytes) -> bool:
    if not dados:
        return False
    if dados.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")):
        return False
    amostra = dados[:4096]
    if b"\x00" in amostra:
        return True
    estranhos = sum(1 for b in amostra if b < 9 or 13 < b < 32)
    return estranhos > len(amostra) * 0.1


def ler(caminho: str, max_bytes: int | None = None) -> str:
    limite = min(max_bytes or LEITURA_PADRAO, LEITURA_MAXIMA)
    try:
        p = Path(_longo(caminho))
        if p.is_dir():
            raise ErroFerramenta("isso é uma pasta; use arquivos.listar")
        tamanho = p.stat().st_size
        with open(p, "rb") as f:            # só bytes: nada é executado nem interpretado
            dados = f.read(limite)
    except ErroFerramenta:
        raise
    except FileNotFoundError:
        raise ErroFerramenta("o arquivo não existe") from None
    except PermissionError:
        raise ErroFerramenta("sem permissão para ler (ou o arquivo está em uso)") from None
    except OSError as e:
        raise ErroFerramenta(f"não foi possível ler ({e.strerror or e})") from None

    cabecalho = f"Arquivo de {_tamanho(tamanho)}"
    if tamanho > limite:
        cabecalho += f" — mostrando só os primeiros {_tamanho(limite)}"
    if _parece_binario(dados):
        hexa = " ".join(f"{b:02x}" for b in dados[:64])
        return (f"{cabecalho}. Parece um arquivo BINÁRIO (programa, imagem, compactado...). "
                f"Primeiros bytes: {hexa}. A análise estática de binários chega na Etapa 11.")
    for codificacao in ("utf-8-sig", "utf-16") if dados.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8",):
        try:
            texto = dados.decode(codificacao)
            break
        except UnicodeDecodeError:
            continue
    else:
        texto = dados.decode("cp1252", errors="replace")
    return f"{cabecalho}:\n{texto}"


# ---------------------------------------------------------------------------
# Busca e hash (só leitura)
# ---------------------------------------------------------------------------
def buscar(pasta: str, padrao: str) -> str:
    """Procura por nome (pedaço do nome ou curinga * ?), sem seguir links e com limite de tempo."""
    padrao = (padrao or "").strip()
    if not padrao:
        raise ErroFerramenta("informe o que procurar")
    if not Path(_longo(pasta)).is_dir():
        raise ErroFerramenta("a pasta não existe")
    curinga = any(c in padrao for c in "*?[")
    alvo = padrao.casefold()
    achados: list[str] = []
    vistos = 0
    inicio = time.monotonic()
    interrompido = ""
    for atual, pastas, arquivos_ in os.walk(_longo(pasta), followlinks=False, onerror=lambda _e: None):
        pastas[:] = [d for d in pastas if not os.path.islink(os.path.join(atual, d))]
        for nome in [*pastas, *arquivos_]:
            vistos += 1
            n = nome.casefold()
            if (fnmatch.fnmatchcase(n, alvo) if curinga else alvo in n):
                achados.append(texto_seguro(os.path.join(atual, nome).removeprefix("\\\\?\\"), 400))
                if len(achados) >= MAX_RESULTADOS_BUSCA:
                    interrompido = f" (parei nos primeiros {MAX_RESULTADOS_BUSCA})"
                    break
        if interrompido:
            break
        if vistos > MAX_ENTRADAS_BUSCA or time.monotonic() - inicio > TEMPO_MAXIMO_BUSCA:
            interrompido = f" (busca interrompida depois de {vistos} itens; procure numa pasta menor)"
            break
    if not achados:
        return f"Nada encontrado com '{texto_seguro(padrao, 200)}' ({vistos} itens vistos){interrompido}."
    return f"{len(achados)} resultado(s){interrompido}:\n" + "\n".join(achados)


def hash_arquivo(caminho: str, algoritmo: str | None = None) -> str:
    algoritmo = algoritmo or "sha256"
    if algoritmo not in ("sha256", "sha1", "md5"):
        raise ErroFerramenta("algoritmo não suportado")
    h = hashlib.new(algoritmo)
    try:
        with open(_longo(caminho), "rb") as f:
            for bloco in iter(lambda: f.read(1024 * 1024), b""):
                h.update(bloco)
    except IsADirectoryError:
        raise ErroFerramenta("isso é uma pasta") from None
    except FileNotFoundError:
        raise ErroFerramenta("o arquivo não existe") from None
    except PermissionError:
        raise ErroFerramenta("sem permissão para ler (ou o arquivo está em uso)") from None
    except OSError as e:
        raise ErroFerramenta(f"não foi possível ler ({e.strerror or e})") from None
    return f"{algoritmo.upper()}: {h.hexdigest()}"


# ---------------------------------------------------------------------------
# Ações que alteram arquivos (todas devolvem como desfazer)
# ---------------------------------------------------------------------------
def _sem_fluxo(caminho: str) -> str:
    if ":" in caminho[2:]:
        raise ErroFerramenta("fluxos NTFS (arquivo:fluxo) não podem ser alterados pelo Nomad")
    return caminho


def _sha256_bytes(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


def sha256_arquivo(caminho: str) -> str:
    h = hashlib.sha256()
    with open(_longo(caminho), "rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def _erro_os(e: OSError, acao: str) -> ErroFerramenta:
    if isinstance(e, PermissionError):
        return ErroFerramenta(f"sem permissão para {acao} (ou o arquivo está em uso)")
    if isinstance(e, FileNotFoundError):
        return ErroFerramenta("o caminho não existe")
    return ErroFerramenta(f"não foi possível {acao} ({e.strerror or e})")


def criar_arquivo(caminho: str, conteudo: str) -> Resultado:
    _sem_fluxo(caminho)
    p = Path(_longo(caminho))
    if not p.parent.is_dir():
        raise ErroFerramenta("a pasta onde o arquivo ficaria não existe (crie a pasta antes)")
    dados = conteudo.encode("utf-8")
    try:
        with open(p, "xb") as f:                # "x": falha se já existir (nunca sobrescreve)
            f.write(dados)
    except FileExistsError:
        raise ErroFerramenta("já existe um arquivo com esse nome (o Nomad não sobrescreve ao criar)") from None
    except OSError as e:
        raise _erro_os(e, "criar o arquivo") from None
    return Resultado(f"Arquivo criado: {caminho} ({len(dados)} bytes).",
                     {"tipo": "criar_arquivo", "caminho": caminho, "sha256": _sha256_bytes(dados)})


def criar_pasta(caminho: str) -> Resultado:
    _sem_fluxo(caminho)
    try:
        os.mkdir(_longo(caminho))
    except FileExistsError:
        raise ErroFerramenta("já existe algo com esse nome") from None
    except FileNotFoundError:
        raise ErroFerramenta("a pasta onde ela ficaria não existe") from None
    except OSError as e:
        raise _erro_os(e, "criar a pasta") from None
    return Resultado(f"Pasta criada: {caminho}.", {"tipo": "criar_pasta", "caminho": caminho})


def _mover_sem_sobrescrever(origem: str, destino: str) -> None:
    o, d = _longo(origem), _longo(destino)
    if not os.path.lexists(o):
        raise ErroFerramenta("o item a mover não existe")
    if os.path.lexists(d):
        raise ErroFerramenta("já existe algo no destino (o Nomad não sobrescreve)")
    if not os.path.isdir(os.path.dirname(d)):
        raise ErroFerramenta("a pasta de destino não existe")
    try:
        os.rename(o, d)
        return
    except OSError as e:
        entre_unidades = getattr(e, "winerror", None) == 17 or e.errno == 18
        if not entre_unidades:
            raise _erro_os(e, "mover") from None
    # Outra unidade: arquivo é copiado, conferido e só então apagado da origem.
    if os.path.isdir(o) and not os.path.islink(o):
        raise ErroFerramenta("mover uma pasta para outra unidade ainda não é suportado (mova os arquivos)")
    try:
        shutil.copy2(o, d)
        if sha256_arquivo(o) != sha256_arquivo(d):
            os.unlink(d)
            raise ErroFerramenta("a cópia não conferiu com o original; nada foi movido")
        os.chmod(o, stat.S_IWRITE | stat.S_IREAD)
        os.unlink(o)
    except ErroFerramenta:
        raise
    except OSError as e:
        raise _erro_os(e, "mover") from None


def mover(origem: str, destino: str) -> Resultado:
    _sem_fluxo(origem)
    _sem_fluxo(destino)
    _mover_sem_sobrescrever(origem, destino)
    return Resultado(f"Movido: {origem} → {destino}.", {"tipo": "mover", "de": origem, "para": destino})


def renomear(caminho: str, novo_nome: str) -> Resultado:
    """`novo_nome` chega do porteiro já como caminho completo, na mesma pasta."""
    _sem_fluxo(caminho)
    _sem_fluxo(novo_nome)
    _mover_sem_sobrescrever(caminho, novo_nome)
    return Resultado(f"Renomeado: {caminho} → {Path(novo_nome).name}.",
                     {"tipo": "mover", "de": caminho, "para": novo_nome})


def sobrescrever(caminho: str, conteudo: str, pasta_backup: Path) -> Resultado:
    _sem_fluxo(caminho)
    p = Path(_longo(caminho))
    if not p.is_file() or p.is_symlink():
        raise ErroFerramenta("só dá para sobrescrever um arquivo que já existe")
    novo = conteudo.encode("utf-8")
    backup = None
    try:
        if p.stat().st_size <= MAX_BACKUP_SOBRESCREVER:
            Path(pasta_backup).mkdir(parents=True, exist_ok=True)
            backup = Path(pasta_backup) / f"{uuid.uuid4().hex}.bak"
            shutil.copy2(p, backup)
        temporario = p.with_name(p.name + ".nomad_tmp")
        temporario.write_bytes(novo)
        os.replace(temporario, p)
    except OSError as e:
        raise _erro_os(e, "sobrescrever") from None
    desfazer = ({"tipo": "sobrescrever", "caminho": caminho, "backup": str(backup), "sha256": _sha256_bytes(novo)}
                if backup else None)
    aviso = "" if backup else " Atenção: o arquivo original era grande demais para guardar uma cópia (não dá para desfazer)."
    return Resultado(f"Arquivo sobrescrito: {caminho} ({len(novo)} bytes).{aviso}", desfazer)


def apagar(caminhos: list[str], lixeira: Lixeira) -> Resultado:
    """Manda cada item para a Lixeira. Os que falharem são informados; os outros seguem."""
    feitos, falhas = [], []
    for c in caminhos:
        try:
            _sem_fluxo(c)
            momento = lixeira.enviar(c)
            feitos.append({"caminho": c, "data": momento})
        except (ErroLixeira, ErroFerramenta) as e:
            falhas.append(f"{c}: {e}")
        except OSError as e:
            falhas.append(f"{c}: {_erro_os(e, 'mandar para a Lixeira')}")
    linhas = [f"{len(feitos)} item(ns) enviado(s) para a Lixeira."]
    linhas += [f"Não foi possível: {f}" for f in falhas]
    return Resultado("\n".join(linhas), {"tipo": "apagar", "itens": feitos} if feitos else None)
