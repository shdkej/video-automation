"""Durable studio queue. The reverse proxy authenticates the admin and the worker."""

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import subprocess
import time
import tempfile
import uuid
import wave
from contextlib import contextmanager

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

MAX_VIDEO = 64 * 1024**2
MAX_VOICE = 16 * 1024**2
LEASE = 1200


class Brief(BaseModel):
    auto_commons: bool = True
    commons_query: str = Field(default="", max_length=120)
    direction: str = Field(min_length=1, max_length=1800)


class PublicSubject(BaseModel):
    text: str = Field(default="", max_length=60)
    kind: str = Field(default="none", pattern="^(object|work|none)$")


def search_term(data, subject):
    if not data.get("auto_commons", False):
        return ""
    manual = data["commons_query"].strip()
    if manual:
        return manual
    term = " ".join(subject.text.split())
    if subject.kind == "none" or not 2 <= len(term) <= 40 or len(term.split()) > 5:
        return ""
    if not re.fullmatch(r"[A-Za-z가-힣0-9][A-Za-z가-힣0-9 -]+", term):
        return ""
    if re.search(
        r"\d{5,}|이름|주소|전화|계좌|주민|진단|환자|거래처|사번|담당자|이메일|비공개|비밀번호|기밀|미공개",
        data["script"] + " " + data["title"],
        re.I,
    ):
        return ""
    if not any(
        term.casefold() in s.casefold() for s in (data["script"], data["title"])
    ):
        return ""
    if term.casefold() == data["script"].strip(" .!?").casefold():
        return ""
    return term


class Shot(BaseModel):
    asset_id: str = Field(pattern=r"^(?:[a-f0-9]{32}|card)$")
    text: str = Field(min_length=1, max_length=160)
    duration: float = Field(gt=0, le=60, allow_inf_nan=False)


class Result(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    shots: list[Shot] = Field(min_length=1, max_length=8)


def inspect_artifact(path, name):
    if name == "voice.wav":
        try:
            with wave.open(str(path)) as wav:
                frames = wav.getnframes()
                duration = frames / wav.getframerate()
                if (
                    wav.getsampwidth() != 2
                    or not 1 <= wav.getnchannels() <= 2
                    or not 0 < duration <= 60
                ):
                    raise ValueError
                wav.setpos(frames - 1)
                if len(wav.readframes(1)) != 2 * wav.getnchannels():
                    raise ValueError
                return duration
        except (EOFError, wave.Error, ValueError, ZeroDivisionError):
            raise HTTPException(422, "WAV 형식이나 길이를 확인해 주세요.")
    try:
        with path.open("rb") as f:
            if f.read(8)[4:] != b"ftyp":
                raise ValueError
        args = [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-format_whitelist",
            "mov",
            "-show_entries",
            "stream=codec_type,codec_name,width,height:format=duration",
            "-of",
            "json",
            str(path),
        ]
        info = json.loads(
            subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=15)
        )
        streams = info["streams"]
        duration = float(info["format"]["duration"])
        if not (
            0 < duration <= 61
            and len(streams) == 2
            and any(
                s.get("codec_name") == "h264"
                and (s.get("width"), s.get("height")) == (1080, 1920)
                for s in streams
            )
            and any(s.get("codec_name") == "aac" for s in streams)
        ):
            raise ValueError
        return duration
    except (KeyError, ValueError, OSError, subprocess.SubprocessError):
        raise HTTPException(422, "1080×1920 영상과 AAC 음성이 담긴 MP4가 필요합니다.")


def create_router(store):
    router = APIRouter()
    db = store.root / "local-jobs.sqlite3"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS worker_presence (id INTEGER PRIMARY KEY, seen REAL NOT NULL)"
        )
        conn.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, pid TEXT NOT NULL, status TEXT NOT NULL,
            created REAL NOT NULL, snapshot TEXT NOT NULL, fence TEXT, expires REAL,
            attempts INTEGER NOT NULL DEFAULT 0, result TEXT)""")

    @contextmanager
    def transaction():
        with sqlite3.connect(db, timeout=8) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN IMMEDIATE")
            # Abandoned leases can be reclaimed twice. Invalidate the former owner's files.
            conn.execute(
                """UPDATE jobs SET status=CASE WHEN attempts>=3 THEN 'failed' ELSE 'queued' END,
                        fence=NULL, expires=NULL WHERE status='running' AND expires < ?""",
                (time.time(),),
            )
            yield conn

    def configured():
        return len(os.environ.get("REEL_WORKER_TOKEN", "")) >= 32

    def authorize(x_reel_worker_token: str = Header(default="")):
        token = os.environ.get("REEL_WORKER_TOKEN", "")
        if not configured() or not hmac.compare_digest(
            token.encode(), x_reel_worker_token.encode()
        ):
            raise HTTPException(403, "워커 인증이 필요합니다.")

    def current(conn, jid, lease):
        row = conn.execute(
            'SELECT * FROM jobs WHERE id=? AND status="running"', (jid,)
        ).fetchone()
        if not row or not hmac.compare_digest(
            row["fence"], hashlib.sha256(lease.encode()).hexdigest()
        ):
            raise HTTPException(409, "만료된 작업입니다.")
        return row

    def directory(row):
        return store.directory(row["pid"]) / "local-jobs" / row["id"] / row["fence"]

    def public(row):
        data = {"id": row["id"], "status": row["status"]}
        if row["status"] == "done":
            data["result"] = json.loads(row["result"])
            base = f"/api/studio/projects/{row['pid']}/local-jobs/{row['id']}"
            data.update(
                video=base + "/reel.mp4",
                voice=base + "/voice.wav",
                needs_media=not bool(json.loads(row["snapshot"])["assets"]),
                sources=[
                    a
                    for a in json.loads(row["snapshot"])["assets"]
                    if a.get("source_url")
                    and a["id"] in {s["asset_id"] for s in data["result"]["shots"]}
                ],
            )
        return data

    @router.get("/projects/{pid}/local-jobs")
    def latest(pid: str):
        store.read(pid)
        with transaction() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE pid=? ORDER BY created DESC LIMIT 1", (pid,)
            ).fetchone()
            return {"enabled": configured(), "job": public(row) if row else None}

    @router.post("/projects/{pid}/local-jobs", status_code=202)
    def submit(pid: str, brief: Brief):
        if not configured():
            raise HTTPException(503, "로컬 워커 연결을 설정해 주세요.")
        project = store.read(pid)
        script = project["script"].strip()
        if not 1 <= len(script) <= 1200:
            raise HTTPException(422, "한국어 낭독 원고를 1~1,200자로 입력해 주세요.")
        assets = [
            {
                "id": a["id"],
                "name": a["name"][:120],
                "kind": a["kind"],
                **{k: a[k] for k in ("source_url", "credit", "license") if a.get(k)},
            }
            for a in project["assets"]
            if a["kind"] in ("image", "video")
        ]
        if len(assets) > 24:
            raise HTTPException(
                422, "로컬 제작은 시각 소재 24개 이하 프로젝트를 지원합니다."
            )
        snapshot = dict(
            script=script,
            title=project["title"],
            direction=brief.direction,
            assets=assets,
            commons_query=brief.commons_query.strip(),
            auto_commons=brief.auto_commons,
        )
        jid = uuid.uuid4().hex
        with transaction() as conn:
            if conn.execute(
                "SELECT 1 FROM jobs WHERE pid=? AND status IN ('queued','running')",
                (pid,),
            ).fetchone():
                raise HTTPException(409, "이미 제작 중인 요청이 있습니다.")
            if (
                conn.execute(
                    "SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')"
                ).fetchone()[0]
                >= 12
            ):
                raise HTTPException(429, "제작 대기열이 가득 찼습니다.")
            conn.execute(
                "INSERT INTO jobs (id,pid,status,created,snapshot) VALUES (?,?,?,?,?)",
                (
                    jid,
                    pid,
                    "queued",
                    time.time(),
                    json.dumps(snapshot, ensure_ascii=False),
                ),
            )
        return {"id": jid, "status": "queued"}

    def touch(conn):
        conn.execute(
            "INSERT OR REPLACE INTO worker_presence (id,seen) VALUES (1,?)",
            (time.time(),),
        )

    @router.get("/local-production/status")
    def presence():
        with transaction() as conn:
            row = conn.execute("SELECT seen FROM worker_presence WHERE id=1").fetchone()
        return {
            "enabled": configured(),
            "connected": bool(row and row["seen"] > time.time() - 65),
        }

    @router.post("/local-worker/heartbeat", dependencies=[Depends(authorize)])
    def heartbeat():
        with transaction() as conn:
            touch(conn)
        return {"ok": True}

    @router.post("/local-worker/claim", dependencies=[Depends(authorize)])
    def claim():
        with transaction() as conn:
            touch(conn)
            row = conn.execute(
                "SELECT * FROM jobs WHERE status='queued' ORDER BY created LIMIT 1"
            ).fetchone()
            if not row:
                return {"job": None}
            snapshot = json.loads(row["snapshot"])
            snapshot["assets"] = [a for a in snapshot["assets"] if not a.get("commons")]
            lease = secrets.token_urlsafe(32)
            conn.execute(
                "UPDATE jobs SET status='running',snapshot=?,fence=?,expires=?,attempts=attempts+1 WHERE id=?",
                (
                    json.dumps(snapshot, ensure_ascii=False),
                    hashlib.sha256(lease.encode()).hexdigest(),
                    time.time() + LEASE,
                    row["id"],
                ),
            )
            return {"job": {"id": row["id"], "lease": lease, **snapshot}}

    worker = APIRouter(prefix="/local-worker/{jid}", dependencies=[Depends(authorize)])

    @worker.post("/resolve-media")
    def resolve_media(jid: str, subject: PublicSubject, x_reel_lease: str = Header()):
        from web import studio_ai

        with transaction() as conn:
            row = current(conn, jid, x_reel_lease)
            data = json.loads(row["snapshot"])
            folder = directory(row)
        term = search_term(data, subject)
        if data["assets"] or not term:
            return {"assets": data["assets"]}
        folder.mkdir(parents=True, exist_ok=True)
        # Only the explicit public search term is sent to Commons.
        items = studio_ai.search_references({}, term, "image", provider="commons")[
            "items"
        ]
        tokens = [t.casefold() for t in term.split() if len(t) > 1]
        candidates = [
            r
            for r in items
            if tokens
            and all(t in r["title"].casefold() for t in tokens)
            and r["importable"]
            and r["license"].strip().lower()
            in (
                "cc0",
                "cc0 1.0",
                "public domain",
                "public domain mark",
                "public domain mark 1.0",
            )
        ][:2]
        found = []
        for reference in candidates:
            try:
                with tempfile.TemporaryDirectory(dir=folder) as tmp:
                    from pathlib import Path
                    from PIL import Image, ImageOps

                    item = studio_ai.import_reference(reference, Path(tmp))
                    with Image.open(item["path"]) as im:
                        if im.width * im.height > 32_000_000:
                            continue
                        img = ImageOps.exif_transpose(im).convert("RGB")
                        img.thumbnail((1800, 1800))
                        aid = uuid.uuid4().hex
                        img.save(folder / (aid + ".png"))
                found.append(
                    dict(
                        id=aid,
                        name=reference["title"],
                        kind="image",
                        commons=True,
                        source_url=reference["source_url"],
                        credit=reference["credit"],
                        license=reference["license"],
                    )
                )
            except (ValueError, OSError, Image.DecompressionBombError):
                continue
        with transaction() as conn:
            row = current(conn, jid, x_reel_lease)
            current_data = json.loads(row["snapshot"])
            if not current_data["assets"]:
                current_data["assets"] = found
                conn.execute(
                    "UPDATE jobs SET snapshot=? WHERE id=?",
                    (json.dumps(current_data, ensure_ascii=False), jid),
                )
            return {"assets": current_data["assets"]}

    @worker.get("/media/{aid}")
    def media(jid: str, aid: str, x_reel_lease: str = Header()):
        with transaction() as conn:
            row = current(conn, jid, x_reel_lease)
            asset = next(
                (a for a in json.loads(row["snapshot"])["assets"] if a["id"] == aid),
                None,
            )
            if not asset:
                raise HTTPException(404, "소재를 찾을 수 없습니다.")
            if asset.get("commons"):
                path = directory(row) / (aid + ".png")
            else:
                path, _ = store.resolve(store.read(row["pid"]), aid)
        return FileResponse(
            path,
            media_type="image/png"
            if asset["kind"] == "image"
            else "application/octet-stream",
        )

    @worker.put("/files/{name}")
    async def upload(
        jid: str, name: str, request: Request, x_reel_lease: str = Header()
    ):
        if name not in ("voice.wav", "reel.mp4"):
            raise HTTPException(404)
        limit = MAX_VIDEO if name == "reel.mp4" else MAX_VOICE
        length = request.headers.get("content-length", "")
        if not length.isdigit() or not 0 < int(length) <= limit:
            raise HTTPException(413, "파일 크기를 확인해 주세요.")
        with transaction() as conn:
            target = directory(current(conn, jid, x_reel_lease))
        target.mkdir(parents=True, exist_ok=True)
        tmp = target / (uuid.uuid4().hex + ".tmp")
        size = 0
        try:
            with tmp.open("xb") as out:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > int(length):
                        raise HTTPException(413)
                    out.write(chunk)
            if size != int(length):
                raise HTTPException(422)
            duration = await run_in_threadpool(inspect_artifact, tmp, name)
            with transaction() as conn:
                current(conn, jid, x_reel_lease)
                tmp.replace(target / name)
                store.write_json(target / (name + ".json"), {"duration": duration})
        finally:
            tmp.unlink(missing_ok=True)
        return {"saved": True}

    @worker.post("/complete")
    def complete(jid: str, result: Result, x_reel_lease: str = Header()):
        with transaction() as conn:
            row = current(conn, jid, x_reel_lease)
            folder = directory(row)
            ids = {a["id"] for a in json.loads(row["snapshot"])["assets"]}
            if not ids:
                ids = {"card"}
            if (
                any(s.asset_id not in ids for s in result.shots)
                or sum(s.duration for s in result.shots) > 61
            ):
                raise HTTPException(422, "장면 구성을 확인해 주세요.")
            if not all((folder / n).is_file() for n in ("voice.wav", "reel.mp4")):
                raise HTTPException(409, "출력 파일이 필요합니다.")
            try:
                sound = json.loads((folder / "voice.wav.json").read_text())["duration"]
                video = json.loads((folder / "reel.mp4.json").read_text())["duration"]
            except (FileNotFoundError, KeyError):
                raise HTTPException(409, "출력 검증 중입니다.")
            if (
                video + 0.05 < sound
                or abs(video - sum(s.duration for s in result.shots)) > 0.15
            ):
                raise HTTPException(422, "음성과 장면의 길이가 맞지 않습니다.")
            conn.execute(
                "UPDATE jobs SET status='done',expires=NULL,result=? WHERE id=?",
                (result.model_dump_json(), jid),
            )
            return {"status": "done"}

    @worker.post("/fail")
    def fail(jid: str, x_reel_lease: str = Header()):
        with transaction() as conn:
            current(conn, jid, x_reel_lease)
            conn.execute(
                "UPDATE jobs SET status='failed',fence=NULL,expires=NULL WHERE id=?",
                (jid,),
            )
        return {"status": "failed"}

    @router.get("/projects/{pid}/local-jobs/{jid}/{name}")
    def artifact(pid: str, jid: str, name: str):
        if name not in ("reel.mp4", "voice.wav"):
            raise HTTPException(404)
        with transaction() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE pid=? AND id=? AND status='done'", (pid, jid)
            ).fetchone()
            if not row:
                raise HTTPException(404)
            return FileResponse(
                directory(row) / name,
                media_type="video/mp4" if name.endswith("mp4") else "audio/wav",
                headers={
                    "Cache-Control": "private, no-store",
                    "X-Content-Type-Options": "nosniff",
                },
            )

    router.include_router(worker)
    return router
