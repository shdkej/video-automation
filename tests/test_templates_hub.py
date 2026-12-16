"""Template hub static mount checks (/templates/)."""
from fastapi.testclient import TestClient

from web.app import app

client = TestClient(app)

EXPECTED_PREVIEWS = [
    "01-subtitle-presets.png",
    "01-subtitle-guide.png",
    "02-reels-standard.png",
    "02-reels-fullbleed.png",
    "02-reels-endcta.png",
    "03-card-glass-cover.png",
    "03-card-glass-type.png",
    "03-card-photo-cover.png",
    "03-card-photo-body.png",
]


def test_templates_hub_index_and_redirect():
    res = client.get("/templates/")
    assert res.status_code == 200
    assert "미니멀 모으기 템플릿 허브" in res.text
    assert res.headers.get("cache-control") == "no-cache"

    res_no_slash = client.get("/templates", follow_redirects=False)
    assert res_no_slash.status_code in (301, 307)
    assert res_no_slash.headers["location"].endswith("/templates/")


def test_templates_hub_assets_and_fig():
    for path in (
        "/templates/minimal-template-hub.fig",
        "/templates/presets.json",
        "/templates/layout.json",
        "/templates/fonts/Galmuri11.woff2",
    ):
        r = client.get(path)
        assert r.status_code == 200, path
        assert len(r.content) > 0, path

    for name in EXPECTED_PREVIEWS:
        r = client.get(f"/templates/previews/{name}")
        assert r.status_code == 200, name
        assert r.content.startswith(b"\x89PNG"), name
