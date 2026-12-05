import io
import json
import sqlite3
import threading
import wave

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from web.studio import create_router

TOKEN = "local-worker-fixture-" + "x" * 40
AUTH = {"X-Reel-Worker-Token": TOKEN}


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("REEL_WORKER_TOKEN", TOKEN)
    app = FastAPI()
    app.include_router(create_router(tmp_path, threading.Semaphore(1)))
    return TestClient(app), tmp_path


def project(c, script="사람이 쓴 원고"):
    return c.post("/api/studio/projects", json={"script": script}).json()["id"]


def prefix(pid):
    return f"/api/studio/projects/{pid}/local-jobs"


def create(c, pid, **kw):
    return c.post(prefix(pid), json={"direction": "두 장면", **kw})


def claim(c):
    job = c.post("/api/studio/local-worker/claim", headers=AUTH).json()["job"]
    return (
        job,
        "/api/studio/local-worker/" + job["id"],
        {**AUTH, "X-Reel-Lease": job["lease"]},
    )


def test_scope_and_expired_owner(api):
    c, root = api
    pid = project(c)
    other = project(c)
    image = io.BytesIO()
    Image.new("RGB", (20, 20)).save(image, "PNG")

    def upload(p):
        return c.post(
            f"/api/studio/projects/{p}/assets",
            files={"files": ("photo.png", image.getvalue(), "image/png")},
        ).json()["assets"][0]["id"]

    allowed, hidden = upload(pid), upload(other)
    assert create(c, pid).status_code == 202
    assert create(c, pid).status_code == 409
    assert c.post("/api/studio/local-worker/claim").status_code == 403
    j, path, h = claim(c)
    assert c.get(path + "/media/" + allowed, headers=h).status_code == 200
    assert c.get(path + "/media/" + hidden, headers=h).status_code == 404
    assert (
        c.get(
            path + "/media/" + allowed, headers=AUTH | {"X-Reel-Lease": "old"}
        ).status_code
        == 409
    )
    assert c.get(prefix(other)).json()["job"] is None
    assert (
        "lease" not in c.get(prefix(pid)).text
        and "origin" not in c.get(prefix(pid)).text
    )
    with sqlite3.connect(root / "local-jobs.sqlite3") as conn:
        conn.execute("UPDATE jobs SET expires=0")
    j2, _, h2 = claim(c)
    assert j2["id"] == j["id"] and h != h2
    assert c.post(path + "/fail", headers=h).status_code == 409
    assert c.post(path + "/fail", headers=h2).status_code == 200


def test_script_only_real_artifacts_and_range(api, tmp_path, monkeypatch):
    from scripts import reel_worker as worker

    c, root = api
    pid = project(c)
    assert create(c, pid).status_code == 202
    j, path, h = claim(c)

    class LocalClient:
        def __init__(self):
            self.headers = dict(AUTH)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def put(self, p, content, headers):
            return c.put(
                "/api/studio/local-worker/" + p,
                content=content.read(),
                headers=self.headers | headers,
            )

        def post(self, p, json):
            return c.post(
                "/api/studio/local-worker/" + p, json=json, headers=self.headers
            )

    monkeypatch.setattr(worker, "studio_client", LocalClient)
    monkeypatch.setattr(
        worker,
        "run_codex",
        lambda j, d: {
            "title": "책상",
            "shots": [{"asset_id": "card", "text": "책상을 비우다."}],
        },
    )

    def fixture_voice(script, path):
        assert script == "사람이 쓴 원고"
        with wave.open(str(path), "wb") as w:
            w.setparams((1, 2, 24000, 0, "NONE", ""))
            w.writeframes(b"\0\0" * 24000)
        return 1

    monkeypatch.setattr(worker, "voicebox", fixture_voice)
    worker.process(j)
    result = c.get(prefix(pid)).json()["job"]
    assert result["status"] == "done" and result["needs_media"]
    partial = c.get(result["video"], headers={"Range": "bytes=0-15"})
    assert partial.status_code == 206 and partial.content[4:8] == b"ftyp"
    assert c.get(result["voice"]).content.startswith(b"RIFF")
    assert c.get(result["video"].replace(pid, project(c))).status_code == 404
    assert all(TOKEN not in p.read_text() for p in root.glob("*/project.json"))
    assert c.post(path + "/fail", headers=h).status_code == 409


def test_public_search_opt_in_and_incomplete_upload(api, monkeypatch):
    from web import studio_ai

    c, _ = api
    pid = project(c, "비공개 원고")
    assert create(c, pid, commons_query="public object").status_code == 202
    j, path, h = claim(c)
    seen = []

    def search(p, q, k, provider):
        seen.append((p, q, k, provider))
        return {"items": []}

    monkeypatch.setattr(studio_ai, "search_references", search)
    assert c.post(path + "/resolve-media", headers=h, json={}).json()["assets"] == []
    assert seen == [({}, "public object", "image", "commons")]
    result = {
        "title": "작업",
        "shots": [{"asset_id": "card", "text": "소재 확인", "duration": 1}],
    }
    assert c.post(path + "/complete", headers=h, json=result).status_code == 409
    assert (
        c.put(path + "/files/voice.wav", headers=h, content=b"invalid").status_code
        == 422
    )
    assert (
        c.put(path + "/files/reel.mp4", headers=h, content=b"invalid").status_code
        == 422
    )
    assert c.get(prefix(pid) + "/" + j["id"] + "/reel.mp4").status_code == 404


def test_auto_search_sends_only_public_object_and_keeps_credit(api, monkeypatch):
    from web import studio_ai
    from web.local_jobs import PublicSubject, search_term

    c, _ = api
    pid = project(c, "Braun SK 4의 투명한 뚜껑을 살펴봅니다.")
    assert create(c, pid).status_code == 202
    _, path, h = claim(c)

    def search(project, query, kind, provider):
        assert (project, query, kind, provider) == (
            {},
            "Braun SK 4",
            "image",
            "commons",
        )
        return {
            "items": [
                {
                    "title": "Braun SK 4 1956.jpg",
                    "license": "CC0",
                    "credit": "Photographer",
                    "source_url": "https://commons.wikimedia.org/wiki/File:Braun_SK_4.jpg",
                    "importable": True,
                }
            ]
        }

    def acquire(item, folder):
        out = folder / "image.png"
        Image.new("RGB", (200, 130)).save(out)
        return {"path": str(out)}

    monkeypatch.setattr(studio_ai, "search_references", search)
    monkeypatch.setattr(studio_ai, "import_reference", acquire)
    found = c.post(
        path + "/resolve-media",
        headers=h,
        json={"text": "Braun SK 4", "kind": "object"},
    ).json()["assets"][0]
    assert found["credit"] == "Photographer" and found["license"] == "CC0"
    assert c.get(path + "/media/" + found["id"], headers=h).content.startswith(
        b"\x89PNG"
    )
    data = dict(
        auto_commons=True,
        commons_query="",
        title="사람",
        script="김민수의 이야기입니다.",
    )
    assert search_term(data, PublicSubject(text="김민수", kind="none")) == ""
    assert search_term(data, PublicSubject(text="not present", kind="work")) == ""
    assert (
        search_term(
            dict(data, auto_commons=False, commons_query="explicit"), PublicSubject()
        )
        == ""
    )


def test_only_authenticated_worker_updates_presence(api):
    c, _ = api
    presence = "/api/studio/local-production/status"
    assert c.get(presence).json() == {"enabled": True, "connected": False}
    assert c.post("/api/studio/local-worker/heartbeat").status_code == 403
    assert c.post("/api/studio/local-worker/claim", headers=AUTH).json() == {
        "job": None
    }
    assert c.get(presence).json()["connected"]
