from __future__ import annotations

from pathlib import Path

from app.main import app
from app.services import (
    anexos_service,
    compat_common,
    conciliacao_service,
    pessoal_dp_service,
    previsoes_adiantamentos_service,
    remessa_service,
)


def test_camada_services_onda3_modulos_e_rotas_ativas():
    assert compat_common._parse_date("2026-12-21") is not None
    assert previsoes_adiantamentos_service.router is not None
    assert conciliacao_service.router is not None
    assert anexos_service.router is not None
    assert remessa_service.router is not None
    assert pessoal_dp_service.router is not None

    routes = {r.path for r in app.routes}
    esperadas = [
        "/api/v2/erp/titulos",
        "/api/v2/erp/previsoes",
        "/api/v2/erp/adiantamentos",
        "/api/v2/erp/conciliar-ofx",
        "/api/v2/erp/remessa/preview",
        "/api/v2/erp/pessoal/gravar-lotes",
        "/api/v2/erp/relatorios/exportar-fechamento-zip",
        "/api/v2/jobs/{job_id}",
    ]
    for rota in esperadas:
        assert rota in routes, f"Rota esperada ausente: {rota}"


def test_erp_compat_desacoplado_abaixo_do_limite_monolitico():
    erp_path = Path(__file__).resolve().parents[1] / "app" / "api" / "v2" / "erp_compat.py"
    total_linhas = len(erp_path.read_text(encoding="utf-8").splitlines())
    assert total_linhas < 2500, f"erp_compat.py voltou a crescer demais: {total_linhas} linhas"
