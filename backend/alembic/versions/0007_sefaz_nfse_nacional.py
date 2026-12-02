"""add nfse nacional adn sync columns and widen chave_acesso

Revision ID: 0007_sefaz_nfse_nacional
Revises: 0006_certificado_sefaz_dfe
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0007_sefaz_nfse_nacional"
down_revision: Union[str, None] = "0006_certificado_sefaz_dfe"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CERT_NEW_COLS = [
    ("ult_nsu_nfse", sa.String(length=20), False, "0"),
    ("max_nsu_nfse", sa.String(length=20), False, "0"),
    ("ultima_sync_nfse", sa.DateTime(timezone=True), True, None),
    ("ultimo_status_nfse", sa.String(length=240), True, None),
]


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if insp.has_table("certificados_digitais"):
        existing = {c["name"] for c in insp.get_columns("certificados_digitais")}
        for name, col_type, nullable, default_val in _CERT_NEW_COLS:
            if name not in existing:
                kwargs = {"nullable": nullable}
                if default_val is not None:
                    kwargs["server_default"] = default_val
                op.add_column("certificados_digitais", sa.Column(name, col_type, **kwargs))

    if insp.has_table("sefaz_documentos_dfe"):
        cols = {c["name"]: c for c in insp.get_columns("sefaz_documentos_dfe")}
        chave_col = cols.get("chave_acesso")
        current_len = getattr(chave_col.get("type"), "length", None) if chave_col else None
        if current_len is not None and current_len < 64:
            if bind.dialect.name == "sqlite":
                with op.batch_alter_table("sefaz_documentos_dfe") as batch_op:
                    batch_op.alter_column(
                        "chave_acesso",
                        existing_type=sa.String(length=current_len),
                        type_=sa.String(length=64),
                        existing_nullable=False,
                    )
            else:
                op.alter_column(
                    "sefaz_documentos_dfe",
                    "chave_acesso",
                    existing_type=sa.String(length=current_len),
                    type_=sa.String(length=64),
                    existing_nullable=False,
                )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if insp.has_table("certificados_digitais"):
        existing = {c["name"] for c in insp.get_columns("certificados_digitais")}
        for name, _, _, _ in reversed(_CERT_NEW_COLS):
            if name in existing:
                op.drop_column("certificados_digitais", name)
