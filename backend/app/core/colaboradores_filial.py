"""
Mapeamento configurável de Lotação (Filial / Centro de Custo) por Colaborador.
Em conformidade com a LGPD e arquitetura multi-tenant SaaS, nenhum nome pessoal real
fica hardcoded no código-fonte. O mapeamento pode ser fornecido via mapa por tenant
ou variável/arquivo privado fora do repositório (LOTACAO_COLABORADORES_JSON / LOTACAO_COLABORADORES_FILE).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import unicodedata


def _norm_nome_lotacao(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(s or ""))
    sem = "".join(c for c in nfkd if not unicodedata.combining(c))
    toks = [t for t in re.sub(r"[^A-Za-z0-9\s]", " ", sem).upper().split() if t not in {"DE", "DA", "DO", "DOS", "DAS"}]
    return " ".join(toks)


def _carregar_lotacao_privada() -> dict[str, str]:
    raw_json = (os.getenv("LOTACAO_COLABORADORES_JSON") or "").strip()
    if raw_json:
        try:
            data = json.loads(raw_json)
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
        except ValueError:
            pass
    arq = (os.getenv("LOTACAO_COLABORADORES_FILE") or "").strip()
    if arq and Path(arq).is_file():
        try:
            data = json.loads(Path(arq).read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
        except (OSError, ValueError):
            pass
    return {}


LOTACAO_COLABORADORES: dict[str, str] = _carregar_lotacao_privada()


def resolver_filial_colaborador(
    nome: str,
    fallback: str = "A Classificar",
    mapa_custom: dict[str, str] | None = None,
) -> str:
    chave = _norm_nome_lotacao(nome)
    if not chave:
        return fallback
    fonte = mapa_custom if mapa_custom is not None else LOTACAO_COLABORADORES
    if not fonte:
        return fallback
    norm_list = sorted(
        [(_norm_nome_lotacao(k), v) for k, v in fonte.items()],
        key=lambda x: len(x[0]),
        reverse=True,
    )
    exata = dict(norm_list)
    if chave in exata:
        return exata[chave]
    for k_norm, fil in norm_list:
        if len(k_norm) >= 8 and (k_norm in chave or chave in k_norm):
            return fil
    return fallback
