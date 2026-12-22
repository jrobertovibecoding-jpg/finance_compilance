"""
Implementação pura (stdlib Python, zero dependências extras) de TOTP RFC 6238 para MFA/2FA
compatível com Google Authenticator, Authy, 1Password e Microsoft Authenticator.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote


def gerar_segredo_totp(n_bytes: int = 20) -> str:
    return base64.b32encode(secrets.token_bytes(n_bytes)).decode("ascii").rstrip("=")


def gerar_uri_totp(secret: str, email: str, issuer: str = "JR FinCloud") -> str:
    label = quote(f"{issuer}:{email}")
    iss = quote(issuer)
    return f"otpauth://totp/{label}?secret={secret}&issuer={iss}&algorithm=SHA1&digits=6&period=30"


def gerar_codigo_totp(secret: str, timestamp: int | None = None, step: int = 30, digits: int = 6) -> str:
    ts = int(time.time()) if timestamp is None else int(timestamp)
    counter = ts // step
    pad = "=" * ((8 - (len(secret) % 8)) % 8)
    key = base64.b32decode(secret.upper() + pad, casefold=True)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10**digits)
    return str(code_int).zfill(digits)


def verificar_codigo_totp(secret: str, codigo: str, janela: int = 1, timestamp: int | None = None) -> bool:
    cod_limpo = "".join(ch for ch in str(codigo or "") if ch.isdigit())
    if len(cod_limpo) != 6 or not secret:
        return False
    ts = int(time.time()) if timestamp is None else int(timestamp)
    for delta in range(-janela, janela + 1):
        esperado = gerar_codigo_totp(secret, timestamp=ts + (delta * 30))
        if hmac.compare_digest(esperado, cod_limpo):
            return True
    return False
