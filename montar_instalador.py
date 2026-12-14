"""
Monta a pasta que vai dentro do instalador do Nomad (Etapa E, versão 8.1).

    python montar_instalador.py <pacote .nomad ou zip público> --python dist/python --saida dist/instalador
                                [--exigir-oficial]

O resultado é dist/instalador/app, exatamente como fica em %LOCALAPPDATA%\\Nomad:
- o código do Nomad, tirado do pacote (o MESMO que o /atualizar instala);
- o Python portátil (python_portatil.py), dentro de app/python;
- o manifesto refeito com tudo isso. A assinatura do autor cobre só a pasta nomad/,
  então ela continua valendo: um instalador montado a partir do pacote OFICIAL
  instala uma cópia OFICIAL. Montado a partir de um zip, a cópia fica NÃO OFICIAL.

O instalacao.json (o que diz "instalado") NÃO entra aqui: quem cria é o próprio
instalador, na hora de instalar. Roda no GitHub Actions (Windows) antes do Inno
Setup. Este arquivo fica FORA da pasta NOMAD.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI / "NOMAD"))

from nomad import atualizacao, chave_publica, integridade  # noqa: E402


class ErroInstalador(Exception):
    pass


def montar(pacote: Path, pasta_python: Path, saida: Path, exigir_oficial: bool = False,
           chave: bytes = chave_publica.CHAVE_PUBLICA_PACOTES) -> tuple[Path, str, bool]:
    """Monta saida/app. Devolve (pasta, versão, oficial)."""
    try:
        aberto = atualizacao.abrir(pacote.read_bytes(), chave)
    except atualizacao.ErroAtualizacao as e:
        raise ErroInstalador(f"o pacote não pôde ser aberto: {e}") from None
    if exigir_oficial and not aberto.oficial:
        raise ErroInstalador("o pacote NÃO tem a assinatura oficial; o instalador oficial não será montado")
    if not (pasta_python / "pythonw.exe").is_file() or not (pasta_python / "python.exe").is_file():
        raise ErroInstalador(f"não achei o Python portátil em {pasta_python} (rode o python_portatil.py antes)")

    app = saida / "app"
    if saida.exists():
        shutil.rmtree(saida)
    app.mkdir(parents=True)
    for rel, dados in aberto.conteudo.arquivos.items():
        destino = app / rel
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(dados)
    shutil.copytree(pasta_python, app / "python", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

    manifesto = integridade.gerar_manifesto(app)
    manifesto = integridade.com_assinatura(manifesto, chave, (aberto.assinatura_codigo,))
    integridade.salvar_manifesto(app, manifesto)

    resultado = integridade.verificar(app, manifesto, modo="completo")
    if not resultado.ok:
        raise ErroInstalador("a pasta montada não passou na conferência de integridade")
    oficial = integridade.estado_assinatura(manifesto, chave) == "oficial"
    if exigir_oficial and not oficial:
        raise ErroInstalador("a assinatura do código não ficou no manifesto")
    return app, aberto.conteudo.versao, oficial


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Monta a pasta do instalador do Nomad.")
    ap.add_argument("pacote", type=Path, help="NOMAD_X.Y.nomad (oficial) ou o zip público (teste)")
    ap.add_argument("--python", type=Path, default=Path("dist/python"))
    ap.add_argument("--saida", type=Path, default=Path("dist/instalador"))
    ap.add_argument("--exigir-oficial", action="store_true")
    a = ap.parse_args(argv)
    try:
        app, versao, oficial = montar(a.pacote, a.python, a.saida, a.exigir_oficial)
    except (ErroInstalador, integridade.ErroIntegridade, OSError) as e:
        print(f"ERRO: {e}", file=sys.stderr)
        return 1
    print(f"Pronto: {app}")
    print(f"Versão: {versao} · {'OFICIAL' if oficial else 'NÃO OFICIAL'}")
    print(f"versao={versao}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
