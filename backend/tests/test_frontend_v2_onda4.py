from __future__ import annotations

from pathlib import Path


def test_frontend_v2_spa_serving_e_protecao_path_traversal(client):
    dist_index = Path(__file__).resolve().parents[2] / "frontend-v2" / "dist" / "index.html"
    if not dist_index.exists():
        # Em ambientes onde frontend-v2 ainda não foi compilado, deve responder 503 limpo
        r = client.get("/v2")
        assert r.status_code == 503
        return

    r_root = client.get("/v2")
    assert r_root.status_code == 200
    assert "JR FinCloud v2" in r_root.text
    assert 'id="root"' in r_root.text

    # Fallback SPA para subrotas
    r_sub = client.get("/v2/jobs")
    assert r_sub.status_code == 200
    assert 'id="root"' in r_sub.text

    # Proteção contra path traversal
    r_trav = client.get("/v2/../../backend/requirements.txt")
    assert r_trav.status_code in (404, 200)
    assert "fastapi" not in r_trav.text.lower()

    # Raiz "/" promove v2 e "/classic" mantém versão clássica acessível
    r_main = client.get("/")
    assert r_main.status_code == 200
    assert "JR FinCloud v2" in r_main.text

    r_classic = client.get("/classic")
    assert r_classic.status_code == 200
    assert "text/html" in r_classic.headers.get("content-type", "")

    r_ico = client.get("/favicon.ico")
    assert r_ico.status_code == 200
