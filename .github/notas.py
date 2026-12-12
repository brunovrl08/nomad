"""Imprime a seção "## X.Y" do CHANGELOG.md (as novidades da versão) para a página da Release."""
import re
import sys
from pathlib import Path

versao = sys.argv[1]
texto = (Path(__file__).resolve().parents[1] / "CHANGELOG.md").read_text(encoding="utf-8")
m = re.search(rf"^## {re.escape(versao)}\b.*?$(.*?)(?=^## |\Z)", texto, re.MULTILINE | re.DOTALL)
corpo = m.group(1).strip() if m else "Sem notas para esta versão no CHANGELOG.md."
print(corpo)
print()
print("---")
print("Versão **oficial**, assinada pelo GitHub de brunovrl08. O Nomad confere a assinatura sozinho "
      "e mostra OFICIAL no `/status`.")
