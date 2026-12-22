"""
Conector API Bancária Itaú (OAuth2 Client Credentials + Certificado mTLS).

Pronto para ativação imediata assim que o gerente Itaú liberar as credenciais
no Portal Itaú Developers (variáveis de ambiente no Railway):
- ITAU_CLIENT_ID
- ITAU_CLIENT_SECRET
- ITAU_CERT_PEM_B64  (certificado .crt em Base64)
- ITAU_KEY_PEM_B64   (chave privada .key em Base64)
- ITAU_API_ENV       ("sandbox" | "production", padrão "production")
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
import hashlib
import os
import tempfile
from typing import Any, Iterator

import requests

ITAU_STS_URLS = {
    "production": "https://sts.itau.com.br/api/oauth/token",
    "sandbox": "https://sandbox.devportal.itau.com.br/api/oauth/jwt",
}

ITAU_API_BASE = {
    "production": "https://secure.api.itau",
    "sandbox": "https://sandbox.devportal.itau.com.br",
}


def itau_api_configurada() -> bool:
    return all(
        bool((os.getenv(k, "") or "").strip())
        for k in ("ITAU_CLIENT_ID", "ITAU_CLIENT_SECRET", "ITAU_CERT_PEM_B64", "ITAU_KEY_PEM_B64")
    )


def _itau_env() -> str:
    val = (os.getenv("ITAU_API_ENV", "production") or "production").strip().lower()
    return "sandbox" if val == "sandbox" else "production"


@contextmanager
def _itau_mtls_temp_files() -> Iterator[tuple[str, str]]:
    cert_b64 = (os.getenv("ITAU_CERT_PEM_B64", "") or "").strip()
    key_b64 = (os.getenv("ITAU_KEY_PEM_B64", "") or "").strip()
    if not cert_b64 or not key_b64:
        raise ValueError("Certificado mTLS do Itaú (ITAU_CERT_PEM_B64 / ITAU_KEY_PEM_B64) não configurado.")

    cert_bytes = base64.b64decode(cert_b64)
    key_bytes = base64.b64decode(key_b64)
    cert_path = ""
    key_path = ""
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".crt") as f_crt:
            f_crt.write(cert_bytes)
            cert_path = f_crt.name
        with tempfile.NamedTemporaryFile(delete=False, suffix=".key") as f_key:
            f_key.write(key_bytes)
            key_path = f_key.name
        yield cert_path, key_path
    finally:
        for p in (cert_path, key_path):
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass


def obter_token_oauth_itau(cert_path: str, key_path: str) -> str:
    client_id = (os.getenv("ITAU_CLIENT_ID", "") or "").strip()
    client_secret = (os.getenv("ITAU_CLIENT_SECRET", "") or "").strip()
    if not client_id or not client_secret:
        raise ValueError("ITAU_CLIENT_ID e ITAU_CLIENT_SECRET não configurados.")

    resp = requests.post(
        ITAU_STS_URLS[_itau_env()],
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        cert=(cert_path, key_path),
        timeout=25,
    )
    resp.raise_for_status()
    token = resp.json().get("access_token")
    if not token:
        raise ValueError("Resposta OAuth2 Itaú sem access_token.")
    return str(token)


def buscar_extrato_itau_api(
    agencia: str,
    conta: str,
    dac: str = "0",
    data_inicio: date | None = None,
    data_fim: date | None = None,
) -> list[dict[str, Any]]:
    """Consulta lançamentos de extrato D+0 na API Itaú Extrato e normaliza para formato interno."""
    if not itau_api_configurada():
        raise ValueError(
            "API Bancária Itaú ainda não configurada. Defina ITAU_CLIENT_ID, ITAU_CLIENT_SECRET, "
            "ITAU_CERT_PEM_B64 e ITAU_KEY_PEM_B64 nas variáveis de ambiente do Railway."
        )

    dt_fim = data_fim or date.today()
    dt_ini = data_inicio or (dt_fim - timedelta(days=7))
    ag = "".join(ch for ch in (agencia or "") if ch.isdigit()).zfill(4)[-4:]
    cc = "".join(ch for ch in (conta or "") if ch.isdigit()).zfill(7)[-7:]
    dv = "".join(ch for ch in (dac or "0") if ch.isdigit())[:1] or "0"
    id_conta = f"{ag}{cc}{dv}"

    with _itau_mtls_temp_files() as (cert_path, key_path):
        token = obter_token_oauth_itau(cert_path, key_path)
        url = f"{ITAU_API_BASE[_itau_env()]}/cash_management/v2/accounts/{id_conta}/statements"
        resp = requests.get(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "x-itau-apikey": (os.getenv("ITAU_CLIENT_ID", "") or "").strip(),
                "Accept": "application/json",
            },
            params={
                "start_date": dt_ini.isoformat(),
                "end_date": dt_fim.isoformat(),
            },
            cert=(cert_path, key_path),
            timeout=30,
        )
        resp.raise_for_status()
        raw = resp.json()

    lancamentos = raw.get("data") or raw.get("statements") or raw.get("lancamentos") or []
    saida: list[dict[str, Any]] = []
    for item in lancamentos:
        dt_str = str(item.get("date") or item.get("dataLancamento") or dt_fim.isoformat())[:10]
        val_raw = item.get("amount") if item.get("amount") is not None else item.get("valor", 0)
        val_dec = Decimal(str(val_raw)).quantize(Decimal("0.01"))
        tipo_raw = str(item.get("type") or item.get("tipo") or "").upper()
        is_credit = tipo_raw in ("C", "CREDIT", "CREDITO") or val_dec > 0
        tipo_norm = "CREDIT" if is_credit else "DEBIT"
        memo = str(item.get("description") or item.get("descricao") or "Lançamento Itaú API").strip()[:255]
        ext_id = str(item.get("id") or item.get("transaction_id") or "")
        if not ext_id:
            seed = f"ITAU_API|{id_conta}|{dt_str}|{abs(val_dec)}|{memo}"
            ext_id = f"ITAU-{hashlib.sha1(seed.encode('utf-8')).hexdigest()[:16]}"

        saida.append(
            {
                "fitid": ext_id[:120],
                "data_movimento": dt_str,
                "tipo": tipo_norm,
                "valor": abs(val_dec),
                "memo": memo,
            }
        )
    return saida
