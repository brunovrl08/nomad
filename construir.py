"""
Gera as duas distribuições do Nomad a partir do MESMO código-fonte.

    python construir.py publica   [--saida PASTA]
    python construir.py dev       [--saida PASTA]

O que sai (na pasta "dist" ao lado deste arquivo, ou em --saida):
    NOMAD_<versão>_<tipo>/NOMAD/...     a pasta pronta para testar, com um manifesto
                                        SEM assinatura (abre como NÃO OFICIAL)
    NOMAD_<versão>_<tipo>.zip           o zip que o GitHub Actions assina (assinar.py); sem
                                        manifesto: o pacote oficial leva a assinatura do código

Distribuição PÚBLICA (o app que qualquer pessoa instala):
- sem nomad/testes/ (os testes rodam no código-fonte, não no app);
- distribuicao.DESENVOLVEDOR = False: edições P, L e 0; sem
  /assinar_manifesto, /proteger e /destravar.
Distribuição de DESENVOLVEDOR (para quem altera o Nomad): tudo, como no
código-fonte. Não existe senha em nenhuma das duas.

Nas duas, só entram o código (nomad/) e os arquivos da raiz que o pacote de
atualização aceita. Motor, modelos, Python, logs e quarentena nunca entram.

Antes de terminar, o construir CONFERE a versão pública:
- os testes não estão lá e a distribuição está marcada como pública;
- o Nomad público carrega (main e inicio) e não oferece o nomad-D.
Se algo falhar, a pasta e o zip não são gerados.

Este arquivo fica FORA da pasta NOMAD (não faz parte do app nem do manifesto).
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
ORIGEM = AQUI / "NOMAD"
ARQUIVOS_RAIZ = ("iniciar_nomad.bat", "verificar_pc.bat", "README.md")
PASTAS_FORA_DO_PUBLICO = ("nomad/testes",)
LINHA_DEV = "DESENVOLVEDOR = True"
LINHA_PUBLICA = "DESENVOLVEDOR = False"


class ErroConstrucao(Exception):
    pass


def versao(origem: Path) -> str:
    texto = (origem / "nomad" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'^VERSAO\s*=\s*"([^"]+)"', texto, re.MULTILINE)
    if not m:
        raise ErroConstrucao("não encontrei VERSAO em nomad/__init__.py")
    return m.group(1)


def _arquivos_do_codigo(origem: Path, publica: bool) -> list[str]:
    """Caminhos relativos (com '/') que entram na distribuição."""
    saida = [rel for rel in ARQUIVOS_RAIZ if (origem / rel).is_file()]
    for atual, pastas, arquivos in os.walk(origem / "nomad"):
        pastas[:] = sorted(p for p in pastas if p != "__pycache__")
        for nome in sorted(arquivos):
            caminho = Path(atual) / nome
            if caminho.is_symlink() or nome.endswith((".pyc", ".pyo")):
                continue
            rel = caminho.relative_to(origem).as_posix()
            if rel == "nomad/manifesto.json" or rel.startswith(".") or "/." in rel:
                continue
            if publica and any(rel.startswith(p + "/") for p in PASTAS_FORA_DO_PUBLICO):
                continue
            saida.append(rel)
    return saida


def _marcar_publica(raiz: Path) -> None:
    p = raiz / "nomad" / "distribuicao.py"
    texto = p.read_text(encoding="utf-8")
    if texto.count(LINHA_DEV + "\n") != 1:
        raise ErroConstrucao("a linha 'DESENVOLVEDOR = True' não está no formato esperado em distribuicao.py")
    p.write_bytes(texto.replace(LINHA_DEV + "\n", LINHA_PUBLICA + "\n").encode("utf-8"))


def conferir_publica(raiz: Path, python: str = sys.executable) -> None:
    """Lança ErroConstrucao se a versão pública tiver qualquer coisa só do desenvolvedor."""
    for rel in PASTAS_FORA_DO_PUBLICO:
        if (raiz / rel).exists():
            raise ErroConstrucao(f"{rel} não pode estar na versão pública")
    if LINHA_PUBLICA + "\n" not in (raiz / "nomad" / "distribuicao.py").read_text(encoding="utf-8"):
        raise ErroConstrucao("distribuicao.py não foi marcado como público")
    # O Nomad público precisa carregar e não pode oferecer o nomad-D.
    teste = ("import sys; sys.dont_write_bytecode = True\n"
             "import nomad.main, nomad.inicio, nomad.edicoes, nomad.sessao, nomad.distribuicao as d\n"
             "assert d.DESENVOLVEDOR is False and d.edicoes_disponiveis() == ('p', 'l', '0')\n")
    r = subprocess.run([python, "-B", "-c", teste], cwd=str(raiz), capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise ErroConstrucao("o Nomad público não carrega:\n" + (r.stderr or r.stdout)[-2000:])


def _gerar_manifesto(raiz: Path, python: str = sys.executable) -> None:
    """Manifesto sem assinatura, feito pelo próprio código gerado, para a pasta poder ser aberta e testada."""
    script = ("import sys; sys.dont_write_bytecode = True\n"
              "from pathlib import Path\nfrom nomad import integridade as i\n"
              "i.salvar_manifesto(Path('.'), i.gerar_manifesto(Path('.')))\n")
    r = subprocess.run([python, "-B", "-c", script], cwd=str(raiz), capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise ErroConstrucao("não foi possível gerar o manifesto:\n" + (r.stderr or r.stdout)[-2000:])


def _zipar(raiz: Path, arquivos: list[str], destino: Path) -> None:
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in arquivos:
            info = zipfile.ZipInfo(f"NOMAD/{rel}", date_time=(2026, 1, 1, 0, 0, 0))   # data fixa: zip reprodutível
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, (raiz / rel).read_bytes())


def construir(tipo: str, saida: Path, origem: Path = ORIGEM) -> tuple[Path, Path]:
    """Devolve (pasta NOMAD gerada, zip)."""
    if tipo not in ("publica", "dev"):
        raise ErroConstrucao("tipo deve ser 'publica' ou 'dev'")
    publica = tipo == "publica"
    v = versao(origem)
    arquivos = _arquivos_do_codigo(origem, publica)
    nome = f"NOMAD_{v}_{tipo}"
    saida.mkdir(parents=True, exist_ok=True)
    final_pasta, final_zip = saida / nome, saida / f"{nome}.zip"

    with tempfile.TemporaryDirectory(prefix="nomad_construir_", dir=saida) as tmp:
        raiz = Path(tmp) / "NOMAD"
        for rel in arquivos:
            alvo = raiz / rel
            alvo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(origem / rel, alvo)
        if publica:
            _marcar_publica(raiz)
            conferir_publica(raiz)
        zip_tmp = Path(tmp) / "pacote.zip"
        _zipar(raiz, arquivos, zip_tmp)
        _gerar_manifesto(raiz)
        if final_pasta.exists():
            shutil.rmtree(final_pasta)
        final_pasta.mkdir()
        shutil.move(str(raiz), str(final_pasta / "NOMAD"))
        shutil.move(str(zip_tmp), str(final_zip))
    return final_pasta / "NOMAD", final_zip


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Gera a distribuição pública ou de desenvolvedor do Nomad.")
    ap.add_argument("tipo", choices=("publica", "dev"))
    ap.add_argument("--saida", type=Path, default=AQUI / "dist")
    args = ap.parse_args(argv)
    try:
        pasta, zip_ = construir(args.tipo, args.saida)
    except ErroConstrucao as e:
        print(f"ERRO: {e}")
        print("Nada foi gerado.")
        return 1
    print(f"Pronto: {pasta}")
    print(f"Zip:    {zip_}")
    if args.tipo == "publica":
        print("Conferido: sem testes, marcada como pública, sem nomad-D; o Nomad público carrega.")
        print("Versão oficial: só o GitHub Actions assina este zip (ver PUBLICAR.md).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
