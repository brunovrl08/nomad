"""
Registro (log) de TODAS as ações, em pcs/<id_do_pc>/logs/acoes_AAAA-MM.jsonl.

Cada linha: data/hora, ação, argumentos, nível do porteiro, decisão, quem
aprovou, tempo real, resultado e a explicação da IA. Conteúdos longos (texto
de um arquivo criado, por exemplo) entram só como tamanho e SHA-256, para o
log não guardar dados do usuário sem necessidade.

O LLM nunca escreve aqui diretamente: só o código do Nomad.
Registrar nunca pode derrubar o Nomad: qualquer erro de gravação é ignorado.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

TAMANHO_MAXIMO_ARQUIVO = 50 * 1024 * 1024
LIMITE_TEXTO = 500


def _resumir(valor: Any) -> Any:
    if isinstance(valor, str) and len(valor) > LIMITE_TEXTO:
        dados = valor.encode("utf-8", errors="replace")
        return {"texto_longo": True, "tamanho": len(dados), "sha256": hashlib.sha256(dados).hexdigest()}
    if isinstance(valor, list):
        return [_resumir(v) for v in valor[:500]] + (["..."] if len(valor) > 500 else [])
    if isinstance(valor, dict):
        return {str(k): _resumir(v) for k, v in list(valor.items())[:50]}
    return valor


class Registro:
    def __init__(self, pasta_logs: Path) -> None:
        self.pasta = Path(pasta_logs)

    @property
    def arquivo_atual(self) -> Path:
        return self.pasta / f"acoes_{datetime.now():%Y-%m}.jsonl"

    def registrar(self, acao: str, decisao: str, **campos: Any) -> None:
        linha = {"data": datetime.now().astimezone().isoformat(timespec="seconds"), "acao": acao, "decisao": decisao}
        linha.update({k: _resumir(v) for k, v in campos.items() if v is not None})
        try:
            if self.pasta.is_symlink():
                return
            self.pasta.mkdir(parents=True, exist_ok=True)
            arq = self.arquivo_atual
            if arq.is_symlink() or (arq.exists() and arq.stat().st_size > TAMANHO_MAXIMO_ARQUIVO):
                return
            with open(arq, "a", encoding="utf-8") as f:
                f.write(json.dumps(linha, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass

    def ler(self, limite: int = 1000) -> list[dict]:
        linhas: list[dict] = []
        try:
            arquivos = sorted(self.pasta.glob("acoes_*.jsonl"))
        except OSError:
            return []
        for arq in arquivos:
            try:
                for texto in arq.read_text(encoding="utf-8", errors="replace").splitlines():
                    try:
                        item = json.loads(texto)
                    except ValueError:
                        continue
                    if isinstance(item, dict):
                        linhas.append(item)
            except OSError:
                continue
        return linhas[-limite:]
