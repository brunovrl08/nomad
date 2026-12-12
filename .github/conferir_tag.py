"""Confere que a tag (vX.Y) é igual à VERSAO do código. Imprime "versao=X.Y" para o GitHub Actions."""
import re
import sys
from pathlib import Path

tag = sys.argv[1] if len(sys.argv) > 1 else ""
texto = (Path(__file__).resolve().parents[1] / "NOMAD" / "nomad" / "__init__.py").read_text(encoding="utf-8")
m = re.search(r'^VERSAO = "([^"]+)"$', texto, re.MULTILINE)
if not m:
    sys.exit("ERRO: não encontrei VERSAO em NOMAD/nomad/__init__.py")
if not re.fullmatch(r"\d{1,4}\.\d{1,4}", m.group(1)):
    sys.exit(f"ERRO: a versão {m.group(1)} não tem o formato X.Y")
if tag != f"v{m.group(1)}":
    sys.exit(f"ERRO: a tag {tag} não bate com a versão do código ({m.group(1)}). Crie a tag v{m.group(1)}.")
print(f"versao={m.group(1)}")
