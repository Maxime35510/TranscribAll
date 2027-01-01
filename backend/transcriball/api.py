"""HTTP and WebSocket API."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from . import __version__, destinations
from .config import Profile, Settings, data_dir
from .db import ACTIVE, QUEUED, TERMINAL, decode_transcript, marks, stored_provenance, stored_warnings
from .diagnostics import run_diagnostics
from .errors import AUDIO_RETRY_CATEGORIES, CATEGORIES
from .export import build_zip, file_name, format_txt
from .filenames import sanitize
from .pipeline import ActionError, Pipeline
from .stats import compute_stats
from .versions import compare, list_versions
from .urls import ParsedInput, canonical_url, parse_csv, parse_text

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

MAX_INPUT_CHARS = 5_000_000
MAX_VIDEOS = 20_000
MAX_INVALID_SHOWN = 200


class InputBody(BaseModel):
    text: str = Field(max_length=MAX_INPUT_CHARS)
    format: Literal["txt", "csv"] = "txt"


class BatchOptions(BaseModel):
    profile: Profile = "balanced"
    language: str = Field(default="auto", pattern=r"^(auto|[a-z]{2,3}(-[A-Za-z0-9]{2,8})?)$")
    force_audio: bool = False
    audio_authorized: bool = False
    force_fresh: bool = False


class FolderBody(BaseModel):
    folder: str = Field(max_length=1024)


class SaveBody(FolderBody):
    name: str = Field(default="", max_length=200)
    include_review: bool = True


class BatchBody(InputBody):
    export_folder: str | None = Field(default=None, max_length=1024)
    auto_export: bool | None = None
    name: str = Field(default="", max_length=200)
    options: BatchOptions = Field(default_factory=BatchOptions)


class ItemActionBody(BaseModel):
    authorize_audio: bool = False
    force_fresh: bool = False
    language: str | None = Field(default=None, pattern=r"^(auto|[a-z]{2,3}(-[A-Za-z0-9]{2,8})?)$")


    vad: bool | None = None
    preprocessing: Literal["level", "none"] | None = None
    profile: Profile | None = None


class VersionBody(BaseModel):
    transcript_id: int


class VerifiedBody(BaseModel):
    verified: bool


class ExportBody(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=MAX_VIDEOS)
    headers: bool | None = None  # None: as in the settings
    timestamps: bool | None = None
    include_review: bool = True


class DownloadBody(BaseModel):
    confirm: bool = False


def pipeline_of(request: Request) -> Pipeline:
    return request.app.state.pipeline


def _guard(action, *args, **kwargs):
    try:
        return action(*args, **kwargs)
    except ActionError as exc:
        raise HTTPException(404 if "not found" in str(exc) else 409, str(exc)) from exc


def _parse(body: InputBody) -> ParsedInput:
    if "\x00" in body.text:
        raise HTTPException(400, "This looks like a binary file. Upload a plain text TXT or CSV file.")
    try:
        return parse_csv(body.text) if body.format == "csv" else parse_text(body.text)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


# Serialisation ----------------------------------------------------------------------------------
ITEM_SELECT = ("SELECT i.*, t.warnings AS t_warnings, t.usable AS t_usable, t.quality AS t_quality, "
               "t.policy AS t_policy, t.verified_at AS t_verified, json_extract(t.evidence, '$.provenance') AS t_provenance FROM items i "
               "LEFT JOIN transcripts t ON t.id=i.transcript_id")


def item_view(row: dict) -> dict:
    error = None
    if row["error_category"]:
        category = CATEGORIES.get(row["error_category"], CATEGORIES["unknown"])
        error = {"category": row["error_category"], "title": category.title, "message": category.message,
                 "detail": row["error_detail"]}
    keys = ("id", "batch_id", "position", "video_id", "url", "title", "duration", "language", "status",
            "method", "progress", "attempts", "processing_seconds", "cached", "transcript_id", "note",
            "priority", "next_retry_at", "audio_authorized", "rejected_id")
    return {**{k: row[k] for k in keys}, "error": error,
            # A retry that has not succeeded (yet) keeps the previous transcript available.
            "earlier_result": bool(row.get("t_usable")) and row["status"] != "completed",
            "usable": bool(row.get("t_usable")) if row["transcript_id"] else False,
            "quality": row.get("t_quality"), "outcome": outcome_of(row), "verified": bool(row.get("t_verified")),
            "provenance": stored_provenance(row.get("t_provenance"), row["method"], row.get("t_policy")),
            "warnings": stored_warnings(row.get("t_warnings"), row.get("t_policy"))}


def outcome_of(row: dict) -> str | None:
    """What the user is told once processing stops: completed, needs_review, rejected or failed."""
    if row["status"] == "completed":
        return "needs_review" if row.get("t_quality") == "needs_review" else "completed"
    if row["status"] == "failed":
        return "rejected" if row["rejected_id"] else "failed"
    return None


async def _read(pipeline: Pipeline, work, *, spanning: bool = False):
    """Run a read on its own connection, so it never waits for a writer.

    A read limited to one batch or one page runs here: handing it to a thread doubled response times
    under load, because the thread waits for the interpreter lock. Searches and reads across many
    batches (`spanning`) are handed off, since their size has no such limit."""
    def run():
        with pipeline.db.snapshot() as view:
            return work(view)

    return await asyncio.to_thread(run) if spanning else run()


def batch_summary(view, batch_id: int) -> dict:
    """What a finished batch needs: why videos failed and which results deserve a second look."""
    rows = view.all("SELECT error_category c, COUNT(*) n FROM items WHERE batch_id=? AND status='failed' "
                           "GROUP BY error_category ORDER BY n DESC", (batch_id,))
    warned = view.one(
        "SELECT COUNT(*) n FROM items i JOIN transcripts t INDEXED BY idx_transcripts_review ON t.id=i.transcript_id "
        "WHERE i.batch_id=? AND i.status='completed' AND t.quality='needs_review'", (batch_id,))["n"]
    return {"failures": [{"category": r["c"], "count": r["n"],
                          "title": CATEGORIES.get(r["c"], CATEGORIES["unknown"]).title} for r in rows],
            "audio_retryable": sum(r["n"] for r in rows if r["c"] in AUDIO_RETRY_CATEGORIES),
            "with_warnings": warned}


def batch_view(pipeline: Pipeline, batch: dict, view=None) -> dict:
    view = view or pipeline.db
    invalid = json.loads(batch["invalid"])
    return {
        # Only computed once the batch stops, so live updates stay cheap.
        "summary": (batch_summary(view, batch["id"])
                    if batch["status"] in ("completed", "cancelled") else None),
        "invalid_count": len(invalid),
        "id": batch["id"], "name": batch["name"], "status": batch["status"],
        "pause_reason": batch["pause_reason"], "created_at": batch["created_at"],
        "finished_at": batch["finished_at"], "options": json.loads(batch["options"]),
        "invalid": invalid[:MAX_INVALID_SHOWN], "duplicates": batch["duplicates"],
        "stats": pipeline.batch_stats(batch["id"], view),
    }


def _like(term: str) -> str:
    return "%" + term.casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# Input and batches --------------------------------------------------------------------------------
@router.get("/health")
def health():
    return {"app": "transcriball", "version": __version__}


@router.post("/parse")
async def parse_input(body: InputBody):
    parsed = await asyncio.to_thread(_parse, body)
    return {"valid": parsed.valid[:500], "valid_count": len(parsed.valid), "invalid": parsed.invalid[:500],
            "invalid_count": len(parsed.invalid), "duplicates": parsed.duplicates}


@router.post("/batches", status_code=201)
async def create_batch(body: BatchBody, request: Request):
    pipeline = pipeline_of(request)
    parsed = await asyncio.to_thread(_parse, body)
    if not parsed.valid:
        raise HTTPException(400, "No valid YouTube video URLs were found.")
    if len(parsed.valid) > MAX_VIDEOS:
        raise HTTPException(400, f"A batch is limited to {MAX_VIDEOS} videos.")
    if body.options.force_audio and not body.options.audio_authorized:
        raise HTTPException(400, "Audio transcription requires confirming that you are authorised to access the audio.")
    name = body.name.strip() or f"Batch {datetime.now():%Y-%m-%d %H:%M}"
    settings = pipeline.settings
    folder = destinations.clean(settings.default_export_folder if body.export_folder is None else body.export_folder)
    auto = settings.auto_export if body.auto_export is None else body.auto_export
    warning = None
    if folder or auto:
        try:
            folder = str(await asyncio.to_thread(destinations.validate_folder, folder))
        except HTTPException as exc:
            if auto:
                raise HTTPException(400, f"{exc.detail} Or turn off automatic ZIP saving for this batch.") from None
            # Nothing depends on the folder yet, and every save checks it again.
            warning = f"The export folder cannot be used now. {exc.detail}"
    options = dict(body.options.model_dump(), export_folder=folder, auto_export=auto)
    batch_id = await asyncio.to_thread(pipeline.db.create_batch, name, options, parsed.valid,
                                       parsed.invalid, parsed.duplicates)
    pipeline.hub.mark(batch_id)
    created = await _read(pipeline, lambda view: batch_view(
        pipeline, view.one("SELECT * FROM batches WHERE id=?", (batch_id,)), view))
    return {**created, "warning": warning}


@router.get("/batches")
async def list_batches(request: Request, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    pipeline = pipeline_of(request)

    def read(view):
        total = view.one("SELECT COUNT(*) n FROM batches")["n"]
        rows = view.all("SELECT * FROM batches ORDER BY id DESC LIMIT ? OFFSET ?",
                        (page_size, (page - 1) * page_size))
        return {"total": total, "batches": [batch_view(pipeline, r, view) for r in rows]}

    return await _read(pipeline, read, spanning=True)


@router.get("/overview")
async def overview(request: Request):
    pipeline = pipeline_of(request)

    def read(view):
        rows = view.all("SELECT status, COUNT(*) n, SUM(cached) cached FROM items GROUP BY status")
        elapsed = view.one("SELECT COALESCE(SUM(active_seconds),0) s FROM batches")["s"]
        totals = compute_stats({r["status"]: r["n"] for r in rows}, cached=sum(r["cached"] or 0 for r in rows),
                               active_seconds=elapsed)
        current = view.all("SELECT * FROM batches WHERE status IN ('running','paused') "
                           "ORDER BY status DESC, id LIMIT 5")
        recent = view.all("SELECT * FROM batches WHERE status NOT IN ('running','paused') ORDER BY id DESC LIMIT 5")
        return {"totals": totals, "active": [batch_view(pipeline, b, view) for b in current],
                "recent": [batch_view(pipeline, b, view) for b in recent]}

    return await _read(pipeline, read, spanning=True)


@router.get("/batches/{batch_id}")
async def get_batch(batch_id: int, request: Request):
    pipeline = pipeline_of(request)

    def read(view):
        batch = view.one("SELECT * FROM batches WHERE id=?", (batch_id,))
        if not batch:
            raise HTTPException(404, "Batch not found")
        return batch_view(pipeline, batch, view)

    return await _read(pipeline, read)


@router.get("/batches/{batch_id}/items")
async def list_items(batch_id: int, request: Request, search: str = "", status: str = "",
                     page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200)):
    where, params = ["i.batch_id=?"], [batch_id]
    if search.strip():
        where.append("(fold(i.title) LIKE ? ESCAPE '\\' OR fold(i.video_id) LIKE ? ESCAPE '\\')")
        params += [_like(search.strip())] * 2
    groups = {"processing": ACTIVE, "pending": QUEUED, **{s: (s,) for s in TERMINAL}}
    if status in groups:
        where.append(f"i.status IN ({marks(groups[status])})")
        params += groups[status]
    elif status == "cached":
        where.append("i.cached=1")
    elif status == "warnings":
        where.append("i.status='completed' AND i.transcript_id IN "  # answered by the index alone
                     "(SELECT id FROM transcripts INDEXED BY idx_transcripts_review WHERE quality='needs_review')")
    elif status == "rejected":
        where.append("i.status='failed' AND i.rejected_id IS NOT NULL")
    clause = " AND ".join(where)

    def read(view):
        total = view.one(f"SELECT COUNT(*) n FROM items i WHERE {clause}", params)["n"]
        rows = view.all(f"{ITEM_SELECT} WHERE {clause} ORDER BY i.position LIMIT ? OFFSET ?",
                        (*params, page_size, (page - 1) * page_size))
        return {"total": total, "items": [item_view(r) for r in rows]}

    return await _read(pipeline_of(request), read, spanning=bool(search.strip()))


@router.post("/batches/{batch_id}/{action}")
async def batch_action(batch_id: int,
                       action: Literal["pause", "resume", "cancel", "retry-failed", "retry-failed-audio"],
                       request: Request, body: ItemActionBody | None = None):
    pipeline = pipeline_of(request)
    if action == "retry-failed-audio":
        affected = _guard(pipeline.retry_failed, batch_id, use_audio=True,
                          authorize_audio=bool(body and body.authorize_audio))
    else:
        affected = _guard({"pause": pipeline.pause, "resume": pipeline.resume, "cancel": pipeline.cancel_batch,
                           "retry-failed": pipeline.retry_failed}[action], batch_id)
    return {"ok": True, "affected": affected}


@router.delete("/batches/{batch_id}")
async def delete_batch(batch_id: int, request: Request):
    _guard(pipeline_of(request).delete_batch, batch_id)
    return {"ok": True}


@router.get("/items/{item_id}")
async def get_item(item_id: int, request: Request):
    db = pipeline_of(request).db
    row = db.one(f"{ITEM_SELECT} WHERE i.id=?", (item_id,))
    if not row:
        raise HTTPException(404, "Video not found")
    attempts = db.all("SELECT attempt, stage, category, detail, created_at FROM attempts WHERE item_id=? "
                      "ORDER BY id DESC LIMIT 20", (item_id,))
    return {**item_view(row), "history": attempts}


@router.post("/items/{item_id}/use")
async def use_version(item_id: int, body: VersionBody, request: Request):
    _guard(pipeline_of(request).use_version, item_id, body.transcript_id)
    return {"ok": True}


@router.post("/items/{item_id}/{action}")
async def item_action(item_id: int, action: Literal["retry", "retry-audio", "skip", "cancel", "prioritize"],
                      request: Request, body: ItemActionBody | None = None):
    pipeline = pipeline_of(request)
    body = body or ItemActionBody()
    if action in ("retry", "retry-audio"):
        _guard(pipeline.retry, item_id, use_audio=action == "retry-audio",
               authorize_audio=body.authorize_audio, force_fresh=body.force_fresh, language=body.language,
               vad=body.vad, preprocessing=body.preprocessing, profile=body.profile)
    else:
        _guard({"skip": pipeline.skip, "cancel": pipeline.cancel_item,
                "prioritize": pipeline.prioritize}[action], item_id)
    return {"ok": True}


# Transcripts --------------------------------------------------------------------------------------
@router.get("/transcripts")
async def list_transcripts(request: Request, search: str = "", language: str = "", method: str = "",
                           batch_id: int | None = None, warnings: bool = False,
                           date_from: float | None = None, date_to: float | None = None,
                           page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    where, params = ["usable=1", "hidden=0"], []
    if search.strip():
        where.append("(fold(title) LIKE ? ESCAPE '\\' OR fold(video_id) LIKE ? ESCAPE '\\' OR fold(text) LIKE ? ESCAPE '\\')")
        params += [_like(search.strip())] * 3
    if language:
        where.append("(language=? OR fold(language) LIKE ? ESCAPE '\\')")
        params += [language, _like(language)[1:-1] + "-%"]
    if method:
        where.append("method=?")
        params.append(method)
    if batch_id is not None:
        where.append("id IN (SELECT transcript_id FROM items WHERE batch_id=? AND transcript_id IS NOT NULL)")
        params.append(batch_id)
    if warnings:
        where.append("quality='needs_review'")
    if date_from is not None:
        where.append("created_at>=?")
        params.append(date_from)
    if date_to is not None:
        where.append("created_at<?")
        params.append(date_to)
    clause = " AND ".join(where)

    def read(db):
        total = db.one(f"SELECT COUNT(*) n FROM transcripts WHERE {clause}", params)["n"]
        rows = db.all(
            f"SELECT id, video_id, url, title, duration, language, method, model, warnings, quality, policy,"
            f" created_at, verified_at, json_extract(evidence, '$.provenance') provenance,"
            f" substr(text,1,240) excerpt FROM transcripts WHERE {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
            (*params, page_size, (page - 1) * page_size))
        for row in rows:
            row["provenance"] = stored_provenance(row["provenance"], row["method"], row["policy"])
            row["warnings"] = stored_warnings(row["warnings"], row.pop("policy"))
        languages = [r["language"] for r in db.all(
            "SELECT DISTINCT language FROM transcripts WHERE usable=1 AND hidden=0 AND language IS NOT NULL "
            "ORDER BY language")]
        return {"total": total, "transcripts": rows, "languages": languages}

    return await _read(pipeline_of(request), read, spanning=True)


def _transcript(request: Request, transcript_id: int) -> dict:
    transcript = pipeline_of(request).db.transcript(transcript_id)
    if not transcript:
        raise HTTPException(404, "Transcript not found")
    return transcript


@router.get("/transcripts/{transcript_id}")
async def get_transcript(transcript_id: int, request: Request):
    return _transcript(request, transcript_id)


@router.get("/transcripts/{transcript_id}/versions")
async def transcript_versions(transcript_id: int, request: Request):
    video = _transcript(request, transcript_id)["video_id"]
    return {"versions": await asyncio.to_thread(list_versions, pipeline_of(request).db, video)}


@router.get("/transcripts/{transcript_id}/compare/{other_id}")
async def compare_transcripts(transcript_id: int, other_id: int, request: Request):
    first, second = _transcript(request, transcript_id), _transcript(request, other_id)
    if first["video_id"] != second["video_id"]:
        raise HTTPException(409, "These transcripts belong to different videos")
    return await asyncio.to_thread(compare, first["text"], second["text"])


@router.put("/transcripts/{transcript_id}/verified")
async def set_verified(transcript_id: int, body: VerifiedBody, request: Request):
    _transcript(request, transcript_id)
    pipeline = pipeline_of(request)
    pipeline.db.execute("UPDATE transcripts SET verified_at=? WHERE id=?",
                        (time.time() if body.verified else None, transcript_id))
    for row in pipeline.db.all("SELECT id, batch_id FROM items WHERE transcript_id=?", (transcript_id,)):
        pipeline.hub.mark(row["batch_id"], row["id"])
    return {"ok": True}


@router.get("/transcripts/{transcript_id}/download")
async def download_transcript(transcript_id: int, request: Request, headers: bool | None = None,
                              timestamps: bool | None = None):
    transcript = _transcript(request, transcript_id)
    settings = pipeline_of(request).settings
    headers = settings.include_headers if headers is None else headers
    timestamps = settings.include_timestamps if timestamps is None else timestamps
    if not transcript["usable"]:
        raise HTTPException(409, "This transcript was rejected by quality checks and cannot be exported.")
    name = file_name(transcript, sanitize(transcript["title"], transcript["video_id"]))
    content = format_txt(transcript, headers, timestamps).replace("\n", "\r\n")
    return Response(content.encode("utf-8", "replace"), media_type="text/plain; charset=utf-8", headers={
        "Content-Disposition": f"attachment; filename=\"{transcript['video_id']}.txt\"; "
                               f"filename*=UTF-8''{quote(name, safe='')}"})


@router.get("/transcripts/{transcript_id}/source")
async def download_source(transcript_id: int, request: Request):
    """The captions or recognition output before cleanup, for checking what was changed."""
    transcript = _transcript(request, transcript_id)
    source = pipeline_of(request).db.transcript_source(transcript_id)
    if source is None:
        raise HTTPException(404, "No source was kept for this transcript")
    return Response(source.encode("utf-8", "replace"), media_type="text/plain; charset=utf-8", headers={
        "Content-Disposition": f"attachment; filename=\"{transcript['video_id']}.source.txt\""})


@router.delete("/transcripts/{transcript_id}")
async def delete_transcript(transcript_id: int, request: Request, permanent: bool = False):
    _transcript(request, transcript_id)
    pipeline = pipeline_of(request)
    hidden, affected = pipeline.db.remove_transcript(transcript_id, permanent)
    for item in affected:
        pipeline.hub.mark(item["batch_id"], item["id"])
    return {"ok": True, "hidden": hidden}


def sweep_exports(folder: Path, older_than: float = 0) -> None:
    """Remove temporary archives; one that is still being sent cannot be removed and is left."""
    for path in folder.glob("*.zip"):
        try:
            if not older_than or time.time() - path.stat().st_mtime > older_than:
                path.unlink()
        except OSError:
            pass


def _zip_response(filename: str, transcripts: list[dict], **kwargs) -> FileResponse:
    folder = data_dir() / "exports"
    folder.mkdir(exist_ok=True)
    sweep_exports(folder, older_than=3600)  # left behind by interrupted downloads
    path, descriptor = destinations.create_file(folder, ".zip")
    os.close(descriptor)
    try:
        build_zip(path, transcripts, **kwargs)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return FileResponse(path, media_type="application/zip", filename=filename,
                        background=BackgroundTask(path.unlink, missing_ok=True))


def _split_for_export(rows: list[dict], include_review: bool) -> tuple[list[dict], list[dict]]:
    """Rejected transcripts are never exported; those needing review only on request. Both are listed."""
    kept, excluded = [], []
    for row in rows:
        quality = row["quality"] if row["usable"] else "rejected"
        if quality == "rejected":
            reason = "rejected by automated checks"
        elif quality == "needs_review" and not include_review:
            reason = "it needs review and was left out on request"
        else:
            kept.append(row)
            continue
        warnings = row["warnings"]
        if isinstance(warnings, str):
            warnings = stored_warnings(warnings, row.get("policy"))
        excluded.append({"video_id": row["video_id"], "title": row["title"], "quality": quality,
                         "reason": reason, "warnings": warnings})
    return kept, excluded


# An export reads one transcript at a time, and only the columns it writes: archives of thousands of
# long transcripts must not be held in memory. One archive is built at a time.
LIGHT = "t.id, t.video_id, t.title, t.quality, t.policy, t.warnings, t.usable"
FULL = ("id, video_id, url, title, duration, language, method, model, quality, policy, warnings, usable,"
        " verified_at, created_at, evidence, text")
_export_slot = threading.Semaphore(1)


def _loader(view, timestamps: bool):
    columns = f"{FULL}, {'segments' if timestamps else chr(39) + '[]' + chr(39) + ' AS segments'}"

    def load(row: dict) -> dict:
        full = view.one(f"SELECT {columns} FROM transcripts WHERE id=?", (row["id"],))
        full["title"] = row["title"]
        return decode_transcript(full)

    return load


async def _export(pipeline: Pipeline, build):
    """Run an archive build in a thread, on one snapshot, after any export already running.

    Waiting happens on the event loop: a few worker threads serve every other handed-off request."""
    def run():
        with _export_slot, pipeline.db.snapshot() as view:  # the lock outlasts an abandoned request
            return build(view)

    async with pipeline.export_queue:
        return await asyncio.to_thread(run)


@router.post("/transcripts/export")
async def export_transcripts(body: ExportBody, request: Request):
    pipeline = pipeline_of(request)
    settings = pipeline.settings
    headers = settings.include_headers if body.headers is None else body.headers
    timestamps = settings.include_timestamps if body.timestamps is None else body.timestamps

    def build(view) -> FileResponse:
        found = (view.one(f"SELECT {LIGHT}, t.hidden, t.url, t.method, t.model, t.created_at FROM transcripts t "
                          "WHERE t.id=?", (i,)) for i in dict.fromkeys(body.ids))
        chosen = [t for t in found if t and not t["hidden"]]
        kept, excluded = _split_for_export(chosen, body.include_review)
        if not kept and not any(e["quality"] == "needs_review" for e in excluded):
            raise HTTPException(404, "None of the selected transcripts can be exported")
        return _zip_response("transcripts.zip", kept, headers=headers, timestamps=timestamps,
                             excluded=excluded, load=_loader(view, timestamps), note_versions=True)

    return await _export(pipeline, build)


@router.get("/batches/{batch_id}/export")
async def export_batch(batch_id: int, request: Request, headers: bool | None = None,
                       timestamps: bool | None = None, include_review: bool = True):
    """A snapshot of the successful videos; safe to call while the batch is running."""
    return await _batch_archive(pipeline_of(request), batch_id, headers, timestamps, include_review)


@router.post("/exports/pick")
def pick_destination():
    return destinations.pick_folder()


@router.post("/exports/open")
def open_destination(body: FolderBody):
    return destinations.open_folder(body.folder)


@router.post("/batches/{batch_id}/export/save")
async def save_batch(batch_id: int, body: SaveBody, request: Request):
    pipeline = pipeline_of(request)
    batch = pipeline.db.one("SELECT id, finished_at FROM batches WHERE id=?", (batch_id,))
    result = await _batch_archive(pipeline, batch_id, include_review=body.include_review, save=body)
    if batch:  # a ZIP saved by hand answers an automatic save that failed
        _record_export(pipeline, batch, {**result, "manual": True}, only_failed=True)
    return result


async def _batch_archive(pipeline, batch_id, headers=None, timestamps=None, include_review=True,
                         save: SaveBody | None = None, finished_at=None):
    settings = pipeline.settings
    headers = settings.include_headers if headers is None else headers
    timestamps = settings.include_timestamps if timestamps is None else timestamps

    def build(view):
        # One snapshot, so the report, the statuses and the files describe the same moment.
        batch = view.one("SELECT * FROM batches WHERE id=?", (batch_id,))
        if not batch:
            raise HTTPException(404, "Batch not found")
        if finished_at is not None and (batch["status"] != "completed" or batch["finished_at"] != finished_at):
            raise HTTPException(409, "The batch has changed.")
        items = view.all(
            "SELECT video_id, url, title, status, method, language, cached, attempts, processing_seconds,"
            " error_category, rejected_id FROM items WHERE batch_id=? ORDER BY position", (batch_id,))
        linked = view.all(
            f"SELECT {LIGHT}, i.title AS item_title, i.video_id AS item_video FROM items i "
            "JOIN transcripts t ON t.id=i.transcript_id WHERE i.batch_id=? ORDER BY i.position", (batch_id,))
        latest_rejected = view.all(
            f"SELECT {LIGHT}, i.title AS item_title FROM items i JOIN transcripts t ON t.id=i.rejected_id "
            "WHERE i.batch_id=? AND i.rejected_id IS NOT i.transcript_id ORDER BY i.position", (batch_id,))
        stats = pipeline.batch_stats(batch_id, view)
        for row in (*linked, *latest_rejected):
            row["title"] = row["item_title"] or row["title"]
        rows, excluded = _split_for_export([*linked, *latest_rejected], include_review)
        quality = {r["item_video"]: r["quality"] for r in linked}
        kept = {r["video_id"] for r in rows}
        invalid = json.loads(batch["invalid"])
        report = {
            "batch": {"id": batch_id, "name": batch["name"], "status": batch["status"],
                      "options": {k: v for k, v in json.loads(batch["options"]).items()
                                  if k in BatchOptions.model_fields},
                      "duplicates_removed": batch["duplicates"],
                      "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      "partial": any(i["status"] not in TERMINAL for i in items)},
            "stats": stats,
            "videos": [{
                "video_id": i["video_id"], "url": canonical_url(i["video_id"]), "title": i["title"],
                "status": i["status"], "method": i["method"], "quality": quality.get(i["video_id"]),
                "outcome": outcome_of({**i, "t_quality": quality.get(i["video_id"])}), "language": i["language"],
                "cached": bool(i["cached"]), "attempts": i["attempts"],
                "processing_seconds": round(i["processing_seconds"], 2),
                "transcript_from_earlier_attempt": i["status"] != "completed" and i["video_id"] in kept,
                "error": i["error_category"] if i["status"] != "completed" else None} for i in items],
            "warnings": {r["video_id"]: found for r in rows
                         if (found := stored_warnings(r["warnings"], r["policy"]))},
            "not_exported": [{k: e[k] for k in ("video_id", "quality", "reason", "warnings")} for e in excluded],
            "invalid_input": invalid,
        }
        kwargs = dict(load=_loader(view, timestamps), excluded=excluded,
            failed_urls=[i["url"] for i in items if i["status"] == "failed"],
            invalid_lines=[e["value"] for e in invalid], report=report, headers=headers, timestamps=timestamps)
        if save:
            return destinations.save_zip(save.folder, save.name or batch["name"], rows, **kwargs)
        return _zip_response(f"{sanitize(batch['name'], 'batch')}.zip", rows, **kwargs)

    return await _export(pipeline, build)


def _record_export(pipeline, batch, result, only_failed: bool = False):
    failed = " AND json_extract(options, '$.export_result.error') IS NOT NULL" if only_failed else ""
    changed = pipeline.db.execute(
        "UPDATE batches SET options=json_set(options, '$.export_result', json(?)) "
        f"WHERE id=? AND status='completed' AND finished_at=?{failed}",
        (json.dumps(result), batch["id"], batch["finished_at"])).rowcount
    if changed:
        pipeline.hub.mark(batch["id"])
    return changed


async def automatic_exports(pipeline: Pipeline, stopping: asyncio.Event):
    """Recover pending work at startup. An interrupted save needs manual verification."""
    ready = pipeline.export_ready
    recovering = True
    ready.set()
    while not stopping.is_set():
        await ready.wait()
        ready.clear()
        try:
            if recovering:
                await asyncio.to_thread(pipeline.db.execute,
                    "UPDATE batches SET options=json_set(options, '$.export_result', json(?)) "
                    "WHERE json_extract(options, '$.export_result.saving')=1",
                    (json.dumps({"error": "Save interrupted. Check the folder before saving again."}),))
                recovering = False
            pending = await asyncio.to_thread(pipeline.db.all,
                "SELECT id, finished_at, options FROM batches WHERE status='completed' "
                "AND json_extract(options, '$.auto_export')=1 "
                "AND json_extract(options, '$.export_result') IS NULL ORDER BY id")
            for batch in pending:
                if stopping.is_set():
                    return
                # Mark the attempt before publishing, so a crash cannot trigger a duplicate.
                if not _record_export(pipeline, batch, {"saving": True}):
                    continue
                try:
                    save = SaveBody(folder=json.loads(batch["options"])["export_folder"])
                    result = await _batch_archive(pipeline, batch["id"], save=save, finished_at=batch["finished_at"])
                except HTTPException as exc:
                    result = {"error": exc.detail}
                except Exception:
                    result = {"error": "Could not create the ZIP. Try Save As or download it in your browser."}
                _record_export(pipeline, batch, result)
        except Exception:
            recovering = True
            log.exception("Could not update automatic exports")
            await asyncio.sleep(2)
            ready.set()


# Settings, models, diagnostics --------------------------------------------------------------------
@router.get("/settings")
async def get_settings(request: Request):
    return pipeline_of(request).settings


@router.put("/settings")
async def put_settings(settings: Settings, request: Request):
    pipeline = pipeline_of(request)
    folder = settings.default_export_folder = destinations.clean(settings.default_export_folder)
    # Check the folder when the export choice changes. An unplugged drive must not stop other changes.
    changed = folder != pipeline.settings.default_export_folder and (folder or settings.auto_export)
    if changed or (settings.auto_export and not pipeline.settings.auto_export):
        settings.default_export_folder = str(await asyncio.to_thread(destinations.validate_folder, folder))
    pipeline.db.save_settings(settings)
    pipeline.settings = settings
    if reset := getattr(pipeline.engine, "reset_gpu", None):
        await asyncio.to_thread(reset)
    return settings


@router.get("/models")
def get_models(request: Request):
    return {"models": pipeline_of(request).engine.models()}


@router.post("/models/{name}/download")
def download_model(name: str, body: DownloadBody, request: Request):
    if not body.confirm:
        raise HTTPException(400, "Model downloads need explicit confirmation.")
    try:
        pipeline_of(request).engine.start_download(name)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"ok": True}


@router.get("/diagnostics")
def diagnostics(request: Request):
    return run_diagnostics(data_dir(), pipeline_of(request).engine)


# Live progress ------------------------------------------------------------------------------------
CLIENT_BACKLOG = 20  # messages a client may fall behind before it is told to refetch instead
SEND_TIMEOUT = 10


class Client:
    """One browser connection with its own queue, so a slow one delays nobody else."""

    def __init__(self, socket, clients: set):
        self.socket, self.clients = socket, clients
        self.queue: asyncio.Queue[str] = asyncio.Queue(CLIENT_BACKLOG)
        self.sender = asyncio.create_task(self._send())

    def push(self, payload: str) -> None:
        if self.queue.full():  # drop what it has not read; it will fetch the current state
            while not self.queue.empty():
                self.queue.get_nowait()
            payload = json.dumps({"messages": [{"type": "refresh"}], "time": time.time()})
        self.queue.put_nowait(payload)

    async def _send(self) -> None:
        try:
            while True:
                await asyncio.wait_for(self.socket.send_text(await self.queue.get()), timeout=SEND_TIMEOUT)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.clients.discard(self)
            with contextlib.suppress(Exception):
                await self.socket.close()


def collect_messages(pipeline: Pipeline) -> str | None:
    batch_ids, item_ids = pipeline.hub.drain()
    if not batch_ids:
        return None
    messages = []
    with pipeline.db.snapshot() as view:
        for batch in view.all(f"SELECT * FROM batches WHERE id IN ({marks(batch_ids)})", tuple(batch_ids)):
            messages.append({"type": "batch", "batch": batch_view(pipeline, batch, view)})
        if len(item_ids) > 200:
            messages.append({"type": "refresh"})
        elif item_ids:
            rows = view.all(f"{ITEM_SELECT} WHERE i.id IN ({marks(item_ids)})", tuple(item_ids))
            messages.append({"type": "items", "items": [item_view(r) for r in rows]})
    return json.dumps({"messages": messages, "time": time.time()})


async def broadcast_loop(app, interval: float = 0.5) -> None:
    pipeline: Pipeline = app.state.pipeline
    while True:
        await asyncio.sleep(interval)
        try:
            if not app.state.sockets:
                pipeline.hub.drain()
                continue
            if payload := collect_messages(pipeline):
                for client in list(app.state.sockets):
                    client.push(payload)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Progress broadcast failed")


@router.websocket("/ws")
async def websocket(socket: WebSocket):
    await socket.accept()
    client = Client(socket, socket.app.state.sockets)
    socket.app.state.sockets.add(client)
    try:
        while True:
            await socket.receive_text()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        socket.app.state.sockets.discard(client)
        client.sender.cancel()
