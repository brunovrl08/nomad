"""
Monta o Python portátil do Nomad: Python 3.12 "embeddable" + Tkinter (Etapa C).

O Python embeddable de python.org é pequeno e não precisa ser instalado, mas
não traz o Tkinter (a janela do Nomad). Este script junta os dois:

    python python_portatil.py python-3.12.10-embed-amd64.zip [--saida dist/python]

- confere o SHA-256 do zip embeddable (fixado abaixo);
- copia o Tkinter (tkinter, _tkinter.pyd, as DLLs do Tcl/Tk e a pasta tcl)
  do Python que está RODANDO este script, que precisa ser da MESMA versão;
- confere que o resultado abre uma janela Tk (num Windows com tela).

Roda no GitHub Actions (Windows). A pasta gerada vai dentro do instalador
(Etapa E). Este arquivo fica FORA da pasta NOMAD.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

VERSAO_PYTHON = "3.12.10"
URL_EMBED = f"https://www.python.org/ftp/python/{VERSAO_PYTHON}/python-{VERSAO_PYTHON}-embed-amd64.zip"
SHA256_EMBED = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"   # do download oficial em python.org
DLLS_TK = ("_tkinter.pyd", "tcl86t.dll", "tk86t.dll", "zlib1.dll")


class ErroPython(Exception):
    pass


def sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def montar(embed_zip: Path, destino: Path, origem_tk: Path = Path(sys.base_prefix)) -> Path:
    versao_atual = ".".join(map(str, sys.version_info[:3]))
    if versao_atual != VERSAO_PYTHON:
        raise ErroPython(f"rode com o Python {VERSAO_PYTHON} (este é o {versao_atual}): o Tkinter precisa ser da "
                         "mesma versão")
    obtido = sha256(embed_zip)
    if not SHA256_EMBED or obtido != SHA256_EMBED:
        raise ErroPython(f"o SHA-256 do zip embeddable não confere (obtido {obtido})")
    if destino.exists():
        shutil.rmtree(destino)
    destino.mkdir(parents=True)
    with zipfile.ZipFile(embed_zip) as z:
        for nome in z.namelist():
            if nome.startswith("/") or ".." in Path(nome).parts:
                raise ErroPython(f"caminho estranho dentro do zip: {nome}")
        z.extractall(destino)
    dlls = origem_tk / "DLLs"
    for nome in DLLS_TK:
        if (dlls / nome).is_file():
            shutil.copy2(dlls / nome, destino / nome)
        elif nome != "zlib1.dll":
            raise ErroPython(f"não achei {nome} em {dlls}")
    shutil.copytree(origem_tk / "Lib" / "tkinter", destino / "tkinter",
                    ignore=shutil.ignore_patterns("__pycache__", "test", "tests"))
    shutil.copytree(origem_tk / "tcl", destino / "tcl",
                    ignore=shutil.ignore_patterns("*demos*", "*.lib"))
    return destino


def conferir(destino: Path) -> None:
    """O Python montado abre o Tkinter (sem depender do Python do sistema)."""
    codigo = ("import sys, tkinter; r = tkinter.Tk(); r.withdraw(); r.update(); r.destroy(); "
              "print(sys.version.split()[0], tkinter.TkVersion)")
    r = subprocess.run([str(destino / "python.exe"), "-I", "-B", "-c", codigo], capture_output=True, text=True,
                       timeout=120)
    if r.returncode != 0:
        raise ErroPython(f"o Python portátil não abriu o Tkinter: {r.stderr.strip()[-500:]}")
    print(f"Conferido: Python {r.stdout.strip()} abre a janela.")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Monta o Python portátil do Nomad com o Tkinter.")
    ap.add_argument("embed_zip", type=Path)
    ap.add_argument("--saida", type=Path, default=Path(__file__).resolve().parent / "dist" / "python")
    ap.add_argument("--sem-conferir", action="store_true")
    args = ap.parse_args(argv)
    try:
        destino = montar(args.embed_zip, args.saida)
        if not args.sem_conferir:
            conferir(destino)
    except ErroPython as e:
        print(f"ERRO: {e}")
        return 1
    print(f"Pronto: {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
