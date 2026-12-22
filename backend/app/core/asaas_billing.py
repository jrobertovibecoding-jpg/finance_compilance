"""
Cliente de integração Asaas para Billing Recorrente SaaS (JR FinCloud).

Suporta Sandbox e Produção via variáveis de ambiente:
- ASAAS_API_KEY
- ASAAS_WEBHOOK_TOKEN
- ASAAS_ENV ("sandbox" | "production", padrão "sandbox")
"""
from __future__ import annotations

from datetime import date, timedelta
import hmac
import os
from typing import Any

import requests

ASAAS_BASE_URLS = {
    "sandbox": "https://sandbox.asaas.com/api/v3",
    "production": "https://api.asaas.com/v3",
}


def asaas_env() -> str:
    val = (os.getenv("ASAAS_ENV", "sandbox") or "sandbox").strip().lower()
    return "production" if val in ("prod", "production") else "sandbox"


def asaas_api_key() -> str:
    return (os.getenv("ASAAS_API_KEY", "") or "").strip()


def asaas_configurado() -> bool:
    return bool(asaas_api_key())


def validar_webhook_token_asaas(header_token: str | None) -> bool:
    esperado = (os.getenv("ASAAS_WEBHOOK_TOKEN", "") or "").strip()
    if not esperado:
        return False
    recebido = (header_token or "").strip()
    if not recebido:
        return False
    return hmac.compare_digest(recebido, esperado)


def _headers() -> dict[str, str]:
    key = asaas_api_key()
    if not key:
        raise ValueError("ASAAS_API_KEY não configurada nas variáveis de ambiente do servidor.")
    return {
        "access_token": key,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _base_url() -> str:
    return ASAAS_BASE_URLS[asaas_env()]


def criar_ou_buscar_cliente_asaas(nome: str, cnpj_cpf: str, email: str, external_ref: str) -> str:
    """Busca cliente pelo CPF/CNPJ no Asaas ou cria um novo; retorna o customer_id."""
    doc = "".join(ch for ch in (cnpj_cpf or "") if ch.isdigit())
    resp_get = requests.get(
        f"{_base_url()}/customers",
        headers=_headers(),
        params={"cpfCnpj": doc} if doc else {"email": email},
        timeout=20,
    )
    resp_get.raise_for_status()
    data = resp_get.json().get("data") or []
    if data:
        return str(data[0]["id"])

    payload = {
        "name": (nome or "Cliente JR FinCloud").strip()[:100],
        "cpfCnpj": doc,
        "email": (email or "").strip().lower(),
        "externalReference": external_ref,
        "notificationDisabled": False,
    }
    resp_post = requests.post(
        f"{_base_url()}/customers",
        headers=_headers(),
        json=payload,
        timeout=20,
    )
    resp_post.raise_for_status()
    return str(resp_post.json()["id"])


def criar_assinatura_recorrente_asaas(
    customer_id: str,
    valor_mensal: float,
    descricao: str,
    external_reference: str,
    billing_type: str = "UNDEFINED",
) -> dict[str, Any]:
    """Cria assinatura mensal recorrente no Asaas (UNDEFINED permite PIX, Boleto ou Cartão no checkout)."""
    bt = (billing_type or "UNDEFINED").strip().upper()
    if bt not in ("UNDEFINED", "BOLETO", "PIX", "CREDIT_CARD"):
        bt = "UNDEFINED"

    prox_venc = (date.today() + timedelta(days=1)).isoformat()
    payload = {
        "customer": customer_id,
        "billingType": bt,
        "value": round(float(valor_mensal), 2),
        "nextDueDate": prox_venc,
        "cycle": "MONTHLY",
        "description": descricao[:250],
        "externalReference": external_reference,
    }
    resp = requests.post(
        f"{_base_url()}/subscriptions",
        headers=_headers(),
        json=payload,
        timeout=25,
    )
    resp.raise_for_status()
    sub = resp.json()
    sub_id = str(sub.get("id") or "")

    # Busca o primeiro pagamento gerado para retornar o link de checkout (invoiceUrl)
    invoice_url = ""
    if sub_id:
        try:
            r_pay = requests.get(
                f"{_base_url()}/subscriptions/{sub_id}/payments",
                headers=_headers(),
                timeout=15,
            )
            if r_pay.ok:
                pays = r_pay.json().get("data") or []
                if pays:
                    invoice_url = str(pays[0].get("invoiceUrl") or pays[0].get("bankSlipUrl") or "")
        except Exception:
            invoice_url = ""

    return {
        "subscription_id": sub_id,
        "status": str(sub.get("status") or "ACTIVE"),
        "next_due_date": str(sub.get("nextDueDate") or prox_venc),
        "invoice_url": invoice_url,
    }


def emitir_cobranca_recebivel_asaas(
    customer_id: str,
    valor: float,
    vencimento: str,
    descricao: str,
    external_reference: str,
    billing_type: str = "UNDEFINED",
) -> dict[str, Any]:
    """Emite cobrança avulsa (Boleto / PIX / Link) no Asaas vinculada a um título de Contas a Receber."""
    bt = (billing_type or "UNDEFINED").strip().upper()
    if bt not in ("UNDEFINED", "BOLETO", "PIX"):
        bt = "UNDEFINED"

    payload = {
        "customer": customer_id,
        "billingType": bt,
        "value": round(float(valor), 2),
        "dueDate": vencimento[:10],
        "description": (descricao or "Cobrança JR FinCloud")[:250],
        "externalReference": external_reference,
    }
    resp = requests.post(
        f"{_base_url()}/payments",
        headers=_headers(),
        json=payload,
        timeout=25,
    )
    resp.raise_for_status()
    pay = resp.json()
    pay_id = str(pay.get("id") or "")

    pix_payload = ""
    if pay_id and bt in ("PIX", "UNDEFINED"):
        try:
            r_pix = requests.get(f"{_base_url()}/payments/{pay_id}/pixQrCode", headers=_headers(), timeout=15)
            if r_pix.ok:
                pix_payload = str(r_pix.json().get("payload") or "")
        except Exception:
            pix_payload = ""

    return {
        "payment_id": pay_id,
        "status": str(pay.get("status") or "PENDING"),
        "invoice_url": str(pay.get("invoiceUrl") or ""),
        "bank_slip_url": str(pay.get("bankSlipUrl") or ""),
        "pix_copia_cola": pix_payload,
    }
