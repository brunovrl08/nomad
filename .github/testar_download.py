"""Teste de verdade do baixador do Nomad (roda no GitHub Actions, com internet).

1. Baixa o motor sem CUDA (o menor) pela lista oficial e confere o SHA-256.
2. Confere que o Hugging Face continua de onde parou (Range → 206), seguindo os redirecionamentos.
"""
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent / "NOMAD"
sys.path.insert(0, str(RAIZ))
from nomad import baixador  # noqa: E402

lista = baixador.carregar_lista(RAIZ)
with tempfile.TemporaryDirectory() as tmp:
    e = baixador.baixar(Path(tmp), lista["motor_sem_cuda"])
    print(f"motor_sem_cuda: {e.tamanho} bytes, SHA-256 confere")

item = lista["modelo_lite"]
with baixador._abrir(item.url, item.tamanho - 4096) as r:
    dados = r.read()
    print(f"modelo_lite: status {r.status}, {len(dados)} bytes a partir do fim, de {r.geturl().split('/')[2]}")
    assert r.status == 206 and len(dados) == 4096, "o Hugging Face não continuou de onde parou"
print("OK")
