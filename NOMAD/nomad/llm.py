"""
Cliente HTTP do motor de IA (API compatível com OpenAI, servida pelo KoboldCpp
em 127.0.0.1).

- Toda requisição leva a chave secreta da sessão (Authorization: Bearer).
- Só fala com 127.0.0.1: nada sai do PC.
- Separa o "raciocínio" do Qwen (<think>...</think> ou reasoning_content) da
  resposta, para o chat mostrar só a resposta (ou o raciocínio com /pensamento).
- Recebe a resposta aos poucos (streaming). Assim dá para impor um LIMITE DE
  RACIOCÍNIO: se a IA passar do limite pensando, a geração é interrompida na
  hora, em vez de gastar minutos e terminar sem resposta nenhuma.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable

TEMPO_MAXIMO_RESPOSTA = 600       # segundos (respostas longas em PCs lentos)
_PENSAMENTO = re.compile(r"<think>(.*?)</think>", re.DOTALL | re.IGNORECASE)


class ErroLLM(Exception):
    pass


@dataclass(frozen=True)
class Resposta:
    texto: str
    pensamento: str
    tokens_gerados: int | None
    segundos: float
    cortado: bool = False          # parou no meio (limite de raciocínio ou de tamanho)


def separar_pensamento(conteudo: str, raciocinio: str | None = None) -> tuple[str, str]:
    """Devolve (pensamento, resposta)."""
    conteudo = conteudo or ""
    pensamentos = [raciocinio.strip()] if raciocinio and raciocinio.strip() else []
    pensamentos += [m.strip() for m in _PENSAMENTO.findall(conteudo)]
    resposta = _PENSAMENTO.sub("", conteudo)
    # Alguns modelos começam a resposta já "dentro" do raciocínio, sem o <think> de abertura.
    if "</think>" in resposta.lower():
        i = resposta.lower().index("</think>")
        pensamentos.append(resposta[:i].strip())
        resposta = resposta[i + len("</think>"):]
    if resposta.lstrip().lower().startswith("<think>"):        # raciocínio cortado no meio
        pensamentos.append(resposta.lstrip()[7:].strip())
        resposta = ""
    return "\n\n".join(p for p in pensamentos if p), resposta.strip()


def resposta_parcial(conteudo: str) -> str | None:
    """A parte do texto que já é RESPOSTA (sem o raciocínio), enquanto ainda chega.
    None = ainda está raciocinando. Não corta espaços do fim: a quebra de linha importa."""
    if "</think>" in conteudo.lower():
        conteudo = conteudo[conteudo.lower().rindex("</think>") + len("</think>"):]
    elif conteudo.lstrip().lower().startswith("<think"):
        return None
    return _PENSAMENTO.sub("", conteudo).lstrip()


class _Acumulador:
    """Junta os pedaços do streaming e mede quanto da resposta ainda é raciocínio."""

    def __init__(self) -> None:
        self.conteudo: list[str] = []
        self.raciocinio: list[str] = []
        self.pedacos_pensando = 0
        self.pedacos = 0
        self._texto = ""
        self.fim: str | None = None
        self.tokens: int | None = None

    def pensando(self) -> bool:
        """Ainda dentro do raciocínio? (veio reasoning_content ou o texto abriu <think> sem fechar)."""
        if "</think>" in self._texto.lower():
            return False
        return (bool(self.raciocinio) and not self._texto.strip()) or self._texto.lstrip().lower().startswith("<think>")

    def receber(self, pedaco: dict) -> None:
        try:
            escolha = pedaco["choices"][0]
        except (KeyError, IndexError, TypeError):
            escolha = {}
        if isinstance(escolha, dict):
            delta = escolha.get("delta") or escolha.get("message") or {}
            if isinstance(delta, dict):
                c = delta.get("content")
                r = delta.get("reasoning_content") or delta.get("reasoning")
                if isinstance(r, str) and r:
                    self.raciocinio.append(r)
                if isinstance(c, str) and c:
                    self.conteudo.append(c)
                    self._texto += c
                if (isinstance(c, str) and c) or (isinstance(r, str) and r):
                    self.pedacos += 1
                    if self.pensando():
                        self.pedacos_pensando += 1
            if isinstance(escolha.get("finish_reason"), str):
                self.fim = escolha["finish_reason"]
        uso = pedaco.get("usage") if isinstance(pedaco, dict) else None
        if isinstance(uso, dict) and isinstance(uso.get("completion_tokens"), int):
            self.tokens = uso["completion_tokens"]

    def tokens_pensando(self) -> int:
        caracteres = sum(map(len, self.raciocinio)) + (len(self._texto) if self.pensando() else 0)
        return max(self.pedacos_pensando, int(caracteres / 4))


class ClienteLLM:
    def __init__(self, porta: int, chave: str, max_tokens: int = 3072) -> None:
        if not 1 <= porta <= 65535:
            raise ValueError("porta inválida")
        self.base = f"http://127.0.0.1:{porta}"
        self.chave = chave
        self.max_tokens = max_tokens
        self._com_kwargs = True                # manda chat_template_kwargs (o motor pode não aceitar)

    def _pedido(self, caminho: str, corpo: dict | None, tempo: float) -> dict:
        dados = json.dumps(corpo).encode("utf-8") if corpo is not None else None
        pedido = urllib.request.Request(self.base + caminho, data=dados, method="POST" if dados else "GET",
                                        headers={"Content-Type": "application/json",
                                                 "Authorization": f"Bearer {self.chave}"})
        # Sem proxy: o tráfego é só local.
        abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with abridor.open(pedido, timeout=tempo) as r:
                return json.loads(r.read(20 * 1024 * 1024).decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as e:
            raise ErroLLM(f"o motor respondeu com erro {e.code}") from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise ErroLLM(f"sem resposta do motor ({getattr(e, 'reason', e)})") from None

    def conversar(self, mensagens: list[dict], max_tokens: int | None = None,
                  limite_pensamento: int | None = None,
                  ao_escrever: Callable[[str], None] | None = None, pensar: bool = False) -> Resposta:
        """Manda a conversa e devolve a resposta. `limite_pensamento` (em tokens): se a IA
        passar disso ainda raciocinando, a geração é interrompida e volta com cortado=True.
        `ao_escrever` recebe a resposta até agora (sem o raciocínio), enquanto a IA escreve.
        `pensar=False` pede ao modelo para responder direto, sem a etapa de raciocínio (enable_thinking
        do modelo de chat). Se o motor recusar esse campo, a pergunta é refeita sem ele."""
        try:
            return self._conversar(mensagens, max_tokens, limite_pensamento, ao_escrever, pensar)
        except ErroLLM as e:
            if "erro 400" not in str(e) or not self._com_kwargs:
                raise
            self._com_kwargs = False            # este motor não aceita o campo: segue sem ele
            return self._conversar(mensagens, max_tokens, limite_pensamento, ao_escrever, pensar)

    def _conversar(self, mensagens: list[dict], max_tokens: int | None, limite_pensamento: int | None,
                   ao_escrever: Callable[[str], None] | None, pensar: bool) -> Resposta:
        inicio = time.perf_counter()          # alta resolução (o monotonic do Windows anda de 15 em 15 ms)
        corpo = {
            "model": "nomad",
            "messages": mensagens,
            "max_tokens": max_tokens or self.max_tokens,
            "temperature": 0.6,
            "top_p": 0.95,
            "top_k": 20,
            "stream": True,
        }
        if self._com_kwargs:
            corpo["chat_template_kwargs"] = {"enable_thinking": bool(pensar)}
        pedido = urllib.request.Request(self.base + "/v1/chat/completions", data=json.dumps(corpo).encode("utf-8"),
                                        method="POST", headers={"Content-Type": "application/json",
                                                                "Authorization": f"Bearer {self.chave}"})
        abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        acc = _Acumulador()
        interrompido = False
        try:
            with abridor.open(pedido, timeout=TEMPO_MAXIMO_RESPOSTA) as r:
                tipo = (r.headers.get("Content-Type") or "").lower()
                if "event-stream" not in tipo:
                    # O motor ignorou o streaming e mandou tudo de uma vez (JSON comum).
                    dados = json.loads(r.read(20 * 1024 * 1024).decode("utf-8", errors="replace"))
                    return self._resposta_inteira(dados, inicio)
                lidos = 0
                for linha in r:
                    lidos += len(linha)
                    if lidos > 20 * 1024 * 1024:
                        break
                    linha = linha.decode("utf-8", errors="replace").strip()
                    if not linha.startswith("data:"):
                        continue
                    carga = linha[5:].strip()
                    if carga == "[DONE]":
                        break
                    try:
                        pedaco = json.loads(carga)
                    except ValueError:
                        continue
                    if isinstance(pedaco, dict):
                        acc.receber(pedaco)
                        if ao_escrever is not None and acc.conteudo and not acc.pensando():
                            parcial = resposta_parcial("".join(acc.conteudo))
                            if parcial:
                                ao_escrever(parcial)
                    if limite_pensamento and acc.pensando() and acc.tokens_pensando() >= limite_pensamento:
                        interrompido = True
                        break
        except urllib.error.HTTPError as e:
            raise ErroLLM(f"o motor respondeu com erro {e.code}") from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise ErroLLM(f"sem resposta do motor ({getattr(e, 'reason', e)})") from None
        if interrompido:
            self.abortar()                    # o motor para de gerar (senão continuaria ocupado)
        segundos = max(time.perf_counter() - inicio, 0.001)
        pensamento, texto = separar_pensamento("".join(acc.conteudo), "".join(acc.raciocinio))
        return Resposta(texto, pensamento, acc.tokens or acc.pedacos or None, segundos,
                        cortado=interrompido or acc.fim == "length")

    @staticmethod
    def _resposta_inteira(dados: dict, inicio: float) -> Resposta:
        segundos = max(time.perf_counter() - inicio, 0.001)
        try:
            escolha = dados["choices"][0]
            msg = escolha["message"]
            conteudo = msg.get("content") or ""
            raciocinio = msg.get("reasoning_content") or msg.get("reasoning")
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ErroLLM("resposta do motor em formato inesperado") from None
        if not isinstance(conteudo, str):
            raise ErroLLM("resposta do motor em formato inesperado")
        uso = dados.get("usage") if isinstance(dados.get("usage"), dict) else {}
        tokens = uso.get("completion_tokens") if isinstance(uso.get("completion_tokens"), int) else None
        pensamento, texto = separar_pensamento(conteudo, raciocinio if isinstance(raciocinio, str) else None)
        return Resposta(texto, pensamento, tokens, segundos, cortado=escolha.get("finish_reason") == "length")

    def pronto(self) -> bool:
        try:
            self._pedido("/api/v1/model", None, 3)
            return True
        except ErroLLM as e:
            return "erro 401" in str(e) or "erro 403" in str(e)    # respondeu: está de pé

    def abortar(self) -> None:
        try:
            self._pedido("/api/extra/abort", {}, 3)
        except ErroLLM:
            pass
