"""
Assinatura digital Ed25519 (RFC 8032), em Python puro (sem dependências).

Por que existe:
  A atualização OFICIAL precisa ser conferida por QUALQUER pessoa, sem senha.
  Com Ed25519 o GitHub do autor assina com uma chave PRIVADA (que só existe
  como secret do GitHub) e o Nomad confere com a chave PÚBLICA gravada no
  código (chave_publica.py). A chave pública só confere: não serve para assinar.

Usado só para conferir/criar UMA assinatura por atualização, então a
velocidade do Python puro (frações de segundo) é suficiente. Testado com os
vetores oficiais da RFC 8032.
"""
from __future__ import annotations

import hashlib

_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_RAIZ_M1 = pow(2, (_P - 1) // 4, _P)          # raiz quadrada de -1 mod p


class AssinaturaInvalida(Exception):
    pass


def _h(dados: bytes) -> int:
    return int.from_bytes(hashlib.sha512(dados).digest(), "little")


# Pontos em coordenadas estendidas (X, Y, Z, T), com x = X/Z, y = Y/Z, x*y = T/Z.
def _somar(a, b):
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    A = (y1 - x1) * (y2 - x2) % _P
    B = (y1 + x1) * (y2 + x2) % _P
    C = t1 * 2 * _D * t2 % _P
    D = z1 * 2 * z2 % _P
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % _P, G * H % _P, F * G % _P, E * H % _P)


def _multiplicar(k: int, ponto):
    resultado = (0, 1, 1, 0)
    while k > 0:
        if k & 1:
            resultado = _somar(resultado, ponto)
        ponto = _somar(ponto, ponto)
        k >>= 1
    return resultado


def _iguais(a, b) -> bool:
    return (a[0] * b[2] - b[0] * a[2]) % _P == 0 and (a[1] * b[2] - b[1] * a[2]) % _P == 0


def _x_de(y: int, sinal: int) -> int | None:
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return None if sinal else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = x * _RAIZ_M1 % _P
    if (x * x - x2) % _P != 0:
        return None
    if (x & 1) != sinal:
        x = _P - x
    return x


_BY = 4 * pow(5, _P - 2, _P) % _P
_BX = _x_de(_BY, 0)
_BASE = (_BX, _BY, 1, _BX * _BY % _P)


def _comprimir(ponto) -> bytes:
    zinv = pow(ponto[2], _P - 2, _P)
    x, y = ponto[0] * zinv % _P, ponto[1] * zinv % _P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _descomprimir(dados: bytes):
    if len(dados) != 32:
        return None
    y = int.from_bytes(dados, "little")
    sinal = y >> 255
    y &= (1 << 255) - 1
    x = _x_de(y, sinal)
    if x is None:
        return None
    return (x, y, 1, x * y % _P)


def _segredo(semente: bytes) -> tuple[int, bytes]:
    if len(semente) != 32:
        raise ValueError("a semente da chave privada precisa ter 32 bytes")
    h = hashlib.sha512(semente).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def chave_publica(semente: bytes) -> bytes:
    a, _ = _segredo(semente)
    return _comprimir(_multiplicar(a, _BASE))


def assinar(semente: bytes, mensagem: bytes) -> bytes:
    a, prefixo = _segredo(semente)
    publica = _comprimir(_multiplicar(a, _BASE))
    r = _h(prefixo + mensagem) % _L
    R = _comprimir(_multiplicar(r, _BASE))
    s = (r + _h(R + publica + mensagem) * a) % _L
    return R + int.to_bytes(s, 32, "little")


def conferir(publica: bytes, mensagem: bytes, assinatura: bytes) -> bool:
    """True só se a assinatura for válida para esta chave pública e esta mensagem."""
    if not isinstance(assinatura, (bytes, bytearray)) or len(assinatura) != 64 or len(publica) != 32:
        return False
    A = _descomprimir(bytes(publica))
    R = _descomprimir(bytes(assinatura[:32]))
    if A is None or R is None:
        return False
    s = int.from_bytes(assinatura[32:], "little")
    if s >= _L:
        return False
    k = _h(bytes(assinatura[:32]) + bytes(publica) + mensagem) % _L
    return _iguais(_multiplicar(s, _BASE), _somar(R, _multiplicar(k, A)))
