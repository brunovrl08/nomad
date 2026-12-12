"""
Assina a versão pública do Nomad. Roda SÓ no GitHub Actions (fluxo publicar.yml),
depois da aprovação do autor no ambiente "assinatura".

    python assinar.py <zip da versão pública> <pasta de saída>

A chave secreta vem da variável de ambiente NOMAD_CHAVE_ASSINATURA (secret do
GitHub). Ela nunca é impressa nem gravada em arquivo.

Antes de assinar, confere:
- que a chave secreta corresponde à chave pública que está no código
  (NOMAD/nomad/chave_publica.py). Se não bater, as cópias instaladas recusariam
  o pacote; o script para sem gerar nada;
- que o zip é o Nomad público (distribuição marcada como pública, sem testes).

Gera NOMAD_<versão>.nomad: o pacote assinado (cabeçalho, assinatura do cabeçalho
e assinatura do código), o mesmo formato que o /atualizar aceita como OFICIAL.
Os arquivos grandes esperados (motor, modelos) vêm de extras.json, se existir.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI / "NOMAD"))

from nomad import atualizacao, chave_publica, ed25519  # noqa: E402

VARIAVEL = "NOMAD_CHAVE_ASSINATURA"


class ErroAssinar(Exception):
    pass


def ler_semente(ambiente=os.environ) -> bytes:
    bruto = (ambiente.get(VARIAVEL) or "").strip()
    if not bruto:
        raise ErroAssinar(f"a variável {VARIAVEL} está vazia (o secret não foi liberado para este passo?)")
    try:
        semente = bytes.fromhex(bruto)
    except ValueError:
        raise ErroAssinar(f"{VARIAVEL} não está em hexadecimal") from None
    if len(semente) != 32:
        raise ErroAssinar(f"{VARIAVEL} precisa ter 32 bytes (64 caracteres hexadecimais)")
    return semente


def ler_extras(caminho: Path) -> list[atualizacao.Extra]:
    if not caminho.is_file():
        return []
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    return list(atualizacao._validar_extras(dados.get("arquivos", [])))


def assinar(zip_publico: Path, saida: Path, semente: bytes, publica: bytes,
            extras: list[atualizacao.Extra] = ()) -> Path:
    if ed25519.chave_publica(semente) != publica:
        raise ErroAssinar("a chave secreta NÃO corresponde à chave pública do código (chave_publica.py). "
                          "Nada foi assinado.")
    dados_zip = Path(zip_publico).read_bytes()
    conteudo = atualizacao.ler_zip(dados_zip)
    if not atualizacao.eh_pacote_publico(conteudo) or any(r.startswith("nomad/testes/") for r in conteudo.arquivos):
        raise ErroAssinar("o zip não é a versão pública (gere com: python construir.py publica). Nada foi assinado.")
    pacote, conteudo = atualizacao.criar_pacote(dados_zip, semente, list(extras))
    aberto = atualizacao.abrir(pacote, publica)
    if not aberto.oficial or not aberto.assinatura_codigo:
        raise ErroAssinar("o pacote gerado não passou na conferência. Nada foi publicado.")
    saida = Path(saida)
    saida.mkdir(parents=True, exist_ok=True)
    destino = saida / f"NOMAD_{conteudo.versao}.nomad"
    destino.write_bytes(pacote)
    return destino


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("Uso: python assinar.py <zip da versão pública> <pasta de saída>")
        return 2
    try:
        semente = ler_semente()
        destino = assinar(Path(argv[0]), Path(argv[1]), semente, chave_publica.CHAVE_PUBLICA_PACOTES,
                          ler_extras(AQUI / "extras.json"))
    except (ErroAssinar, atualizacao.ErroAtualizacao, OSError, ValueError) as e:
        print(f"ERRO: {e}")
        return 1
    sha = hashlib.sha256(destino.read_bytes()).hexdigest()
    print(f"Assinado: {destino.name}")
    print(f"SHA-256:  {sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
