"""Regression tests for the web app's request and upload guards."""
import pytest
from fastapi.routing import APIRoute

SAFE = {"GET", "HEAD", "OPTIONS"}
CROSS_SITE = [{"Sec-Fetch-Site": "cross-site"}, {"Origin": "http://other.example"}]


def _state_changing_routes(app):
    routes = []
    for route in app.routes:
        if isinstance(route, APIRoute):
            for method in sorted(route.methods - SAFE):
                routes.append((method, route.path))
    return routes


def test_there_are_state_changing_routes_to_check(web_app):
    paths = {path for _, path in _state_changing_routes(web_app.app)}
    assert {"/reset", "/upload", "/chat", "/api/set-model", "/api/set-config"} <= paths


@pytest.mark.parametrize("headers", CROSS_SITE, ids=["sec-fetch-site", "origin"])
def test_every_state_changing_route_refuses_other_sites(web_app, web_client, headers):
    for method, path in _state_changing_routes(web_app.app):
        resp = web_client.request(method, path, json={}, headers=headers)
        assert resp.status_code == 403, f"{method} {path} answered {resp.status_code}"


def test_reset_from_another_site_keeps_the_conversation(web_app, web_client, monkeypatch):
    saved = []
    monkeypatch.setattr(web_app, "save_history", lambda request, history: saved.append(history))
    resp = web_client.post("/reset", headers={"Sec-Fetch-Site": "cross-site"})
    assert resp.status_code == 403
    assert saved == []


def test_image_upload_names_are_escaped_in_the_page(web_client):
    name = '"><img src=x onerror=alert(1)>.png'
    resp = web_client.post("/upload", files={"file": (name, b"\x89PNG\r\n\x1a\n", "image/png")})
    assert resp.status_code == 200

    page = web_client.get("/").text
    assert "<img src=x onerror" not in page
    assert "&lt;img src=x onerror=alert(1)&gt;.png" in page


@pytest.mark.parametrize("stored", ["../outside.txt", "..\\outside.txt", "sub/../../outside.txt"])
def test_deleting_uploads_never_leaves_the_upload_folder(web_app, tmp_path, stored):
    outside = tmp_path / "data" / "outside.txt"
    outside.write_text("keep me")

    web_app.delete_uploads([{"role": "user", "file": {"filename": "x.txt", "stored_name": stored}}])

    assert outside.exists()


def test_deleting_uploads_ignores_absolute_stored_names(web_app, tmp_path):
    outside = tmp_path / "elsewhere.txt"
    outside.write_text("keep me")

    web_app.delete_uploads([{"role": "user", "file": {"filename": "x.txt", "stored_name": str(outside)}}])

    assert outside.exists()
