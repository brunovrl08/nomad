"""
Motor de IA FALSO, só para os testes: imita a API do KoboldCpp em 127.0.0.1.

Uso: python motor_falso.py --port N --password CHAVE
As respostas vêm da variável de ambiente NOMAD_TESTE_RESPOSTAS (lista JSON de
textos); quando acabam, responde "ok". Se NOMAD_TESTE_FALHAR=1, fecha na hora.
"""
import argparse
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--password", required=True)
    a = p.parse_args()
    if os.environ.get("NOMAD_TESTE_FALHAR") == "1":
        sys.exit(3)
    respostas = json.loads(os.environ.get("NOMAD_TESTE_RESPOSTAS", "[]"))

    class Manipulador(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def _json(self, codigo: int, dados: dict) -> None:
            corpo = json.dumps(dados).encode()
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def do_GET(self):
            if self.path == "/api/v1/model":
                self._json(200, {"result": "koboldcpp/falso"})
            else:
                self._json(404, {})

        def do_POST(self):
            tamanho = int(self.headers.get("Content-Length") or 0)
            corpo = json.loads(self.rfile.read(tamanho) or b"{}")
            if self.headers.get("Authorization") != f"Bearer {a.password}":
                return self._json(401, {"error": "chave errada"})
            if self.path == "/api/extra/abort":
                return self._json(200, {"success": True})
            if self.path != "/v1/chat/completions":
                return self._json(404, {})
            texto = respostas.pop(0) if respostas else "ok"
            if texto == "__ECO_ULTIMA__":
                texto = "ECO: " + corpo["messages"][-1]["content"]
            self._json(200, {"choices": [{"message": {"role": "assistant", "content": texto}}],
                             "usage": {"completion_tokens": 40}})

    ThreadingHTTPServer(("127.0.0.1", a.port), Manipulador).serve_forever()


if __name__ == "__main__":
    main()
