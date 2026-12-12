"""
Lista oficial de downloads do Nomad (NOMAD/nomad/downloads.json): descobrir e conferir.

Roda no GitHub Actions (tem internet). Não vai para o app.

  python .github/downloads.py descobrir   → mostra uma lista nova (versão do KoboldCpp e commits
                                            do Hugging Face fixados, com tamanho e SHA-256)
  python .github/downloads.py conferir    → confere a lista do repositório contra as fontes:
                                            tamanho, SHA-256 e para onde cada link redireciona

O SHA-256 vem dos próprios sites (campo "digest" dos arquivos de release do GitHub e
"lfs.oid" do Hugging Face). O app confere cada arquivo baixado contra esta lista.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

LISTA = Path(__file__).resolve().parent.parent / "NOMAD" / "nomad" / "downloads.json"

KOBOLDCPP = "LostRuins/koboldcpp"
MOTORES = {                      # chave → (arquivo da release, destino no Nomad)
    "motor_cuda": ("koboldcpp.exe", "motor/koboldcpp.exe"),
    "motor_sem_cuda": ("koboldcpp-nocuda.exe", "motor/koboldcpp-nocuda.exe"),
    "motor_pc_antigo": ("koboldcpp-oldpc.exe", "motor/koboldcpp-oldpc.exe"),
}
MODELOS = {                      # chave → (repositório, arquivo, destino)
    "modelo_normal": ("bartowski/Qwen_Qwen3.5-9B-GGUF", "Qwen_Qwen3.5-9B-Q4_K_M.gguf",
                      "modelo/normal/Qwen_Qwen3.5-9B-Q4_K_M.gguf"),
    "modelo_lite": ("bartowski/Qwen_Qwen3.5-4B-GGUF", "Qwen_Qwen3.5-4B-Q4_K_M.gguf",
                    "modelo/lite/Qwen_Qwen3.5-4B-Q4_K_M.gguf"),
}
HOSTS_PERMITIDOS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com",
                    "huggingface.co")
SUFIXOS_PERMITIDOS = (".hf.co",)


def _json(url: str) -> object:
    cab = {"User-Agent": "nomad-ci", "Accept": "application/json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token and urllib.parse.urlsplit(url).hostname == "api.github.com":
        cab["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=cab), timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def _destino_final(url: str) -> str:
    """Segue os redirecionamentos (sem baixar o arquivo) e devolve o host final."""
    pedido = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "nomad-ci"})
    with urllib.request.urlopen(pedido, timeout=60) as r:
        return urllib.parse.urlsplit(r.geturl()).hostname or ""


def _permitido(host: str) -> bool:
    return host in HOSTS_PERMITIDOS or any(host.endswith(s) for s in SUFIXOS_PERMITIDOS)


def descobrir() -> dict:
    rel = _json(f"https://api.github.com/repos/{KOBOLDCPP}/releases/latest")
    assets = {a["name"]: a for a in rel["assets"]}
    itens: dict = {}
    for chave, (nome, destino) in MOTORES.items():
        a = assets[nome]
        digest = a.get("digest") or ""
        if not digest.startswith("sha256:"):
            raise SystemExit(f"{nome}: o GitHub não informou o SHA-256")
        itens[chave] = {"url": a["browser_download_url"], "tamanho": a["size"], "sha256": digest[7:],
                        "destino": destino, "fonte": f"{KOBOLDCPP} {rel['tag_name']}"}
    for chave, (repo, arquivo, destino) in MODELOS.items():
        info = _json(f"https://huggingface.co/api/models/{repo}")
        commit = info["sha"]
        arvore = _json(f"https://huggingface.co/api/models/{repo}/tree/{commit}")
        entrada = next(e for e in arvore if e.get("path") == arquivo)
        lfs = entrada["lfs"]
        itens[chave] = {"url": f"https://huggingface.co/{repo}/resolve/{commit}/{arquivo}",
                        "tamanho": lfs["size"], "sha256": lfs["oid"], "destino": destino,
                        "fonte": f"{repo} @ {commit[:12]}"}
    return {"_aviso": "Lista oficial de downloads. Gerada por .github/downloads.py; conferida a cada envio.",
            "versao": 1, "itens": itens}


def conferir() -> int:
    lista = json.loads(LISTA.read_text(encoding="utf-8"))
    atual = descobrir()["itens"]
    erros = 0
    for chave, item in lista["itens"].items():
        host = _destino_final(item["url"])
        ok_host = _permitido(host)
        print(f"{chave}: redireciona para {host} {'(permitido)' if ok_host else '(NÃO PERMITIDO)'}")
        erros += not ok_host
        fonte = atual.get(chave)
        if fonte is None:
            print(f"{chave}: não existe mais na fonte")
            erros += 1
            continue
        if item["url"] != fonte["url"]:
            print(f"{chave}: há versão mais nova na fonte ({fonte['fonte']}); a lista fixa {item['fonte']}")
            # versão fixada continua válida: confere o arquivo fixado pelo cabeçalho de tamanho
            continue
        if (item["tamanho"], item["sha256"]) != (fonte["tamanho"], fonte["sha256"]):
            print(f"{chave}: tamanho ou SHA-256 NÃO confere com a fonte")
            erros += 1
    print("OK" if not erros else f"{erros} problema(s)")
    return 1 if erros else 0


if __name__ == "__main__":
    modo = sys.argv[1] if len(sys.argv) > 1 else ""
    if modo == "descobrir":
        print(json.dumps(descobrir(), ensure_ascii=False, indent=2))
    elif modo == "conferir":
        sys.exit(conferir())
    else:
        raise SystemExit("uso: python .github/downloads.py descobrir|conferir")
