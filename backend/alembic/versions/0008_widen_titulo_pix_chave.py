"""widen titulos.pix_chave to Text for PIX Copia e Cola EMV payloads

Revision ID: 0008_widen_titulo_pix_chave
Revises: 0007_sefaz_nfse_nacional
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0008_widen_titulo_pix_chave"
down_revision: Union[str, None] = "0007_sefaz_nfse_nacional"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("titulos"):
        return

    with op.batch_alter_table("titulos") as batch_op:
        batch_op.alter_column(
            "pix_chave",
            existing_type=sa.String(length=140),
            type_=sa.Text(),
            existing_nullable=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("titulos"):
        return

    with op.batch_alter_table("titulos") as batch_op:
        batch_op.alter_column(
            "pix_chave",
            existing_type=sa.Text(),
            type_=sa.String(length=140),
            existing_nullable=True,
        )
