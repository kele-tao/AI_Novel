"""Smoke: the app boots, serves the UI and exposes the v1 contract."""
from __future__ import annotations


def test_index_page(client):
    response = client.get("/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "AI Novelist" in body
    assert "cdn.jsdelivr" not in body, "页面必须完全离线可用（不得引用外网 CDN）"


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"


def test_config_contract(client):
    payload = client.get("/api/v1/config").get_json()
    assert payload["app_name"]
    assert payload["mock_mode"] is True
    assert payload["novel_templates"]
    assert payload["features"]["story_bible"] is True


def test_ops_health(client):
    payload = client.get("/api/v1/ops/health").get_json()
    assert payload["status"] == "ok"
    assert "queue" in payload and "worker" in payload


def test_unknown_route_returns_error_object(client):
    response = client.get("/api/v1/definitely-not-there")
    assert response.status_code == 404
    assert "error" in response.get_json()
