"""Release regressions against both real archive endpoints on isolated data."""
import io
import json
import unicodedata
import zipfile

import pytest
from fastapi.testclient import TestClient

from fakes import FakeEngine, FakeProvider, video_id
from test_api import BASE
from transcriball.db import Database
from transcriball.main import create_app
from transcriball.urls import canonical_url


def save(db, n, title, quality="completed", provenance="original", text=None):
    vid = video_id(n)
    return db.save_transcript(video_id=vid, url=canonical_url(vid), title=title, duration=6,
                              language="en", requested_language="auto", method="manual_captions",
                              model=None, settings_key="", text=text or f"Body №{n} — {title}",
                              segments=[], quality=quality, warnings=["Check this note."],
                              evidence={"provenance": provenance})


def seed(db, records):
    batch = db.create_batch("ZIP", {}, [{"video_id": video_id(n), "url": canonical_url(video_id(n))}
                                        for n, *_ in records], [])
    ids = []
    for n, title, quality in records:
        tid = save(db, n, title, quality)
        ids.append(tid)
        db.execute("UPDATE items SET status='completed', transcript_id=?, title=? WHERE batch_id=? AND video_id=?",
                   (tid, title, batch, video_id(n)))
    db.execute("UPDATE batches SET status='completed' WHERE id=?", (batch,))
    return batch, ids


def start(path):
    return TestClient(create_app(database=path, provider=FakeProvider(), engine=FakeEngine(),
                                 dist=path.parent), base_url=BASE)


def archive(response):
    assert response.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(response.content))
    assert len({unicodedata.normalize("NFC", n.casefold()) for n in z.namelist()}) == len(z.namelist())
    assert all(len(n.encode("utf-16-le")) <= 124 * 2 for n in z.namelist())
    return z


@pytest.mark.parametrize("order", [(1, 2, 3, 4), (3, 2, 1, 4), (2, 1, 4, 3)])
def test_r1_report_and_library_point_to_exact_transcript_bytes(tmp_path, order):
    titles = ["Recording", "Recording [needs review] [vid00000003]", "Recording [needs review]",
              "Recording [needs review] [vid00000003] (2)", "Straße", "STRASSE", "É", "E\u0301",
              "review_Warnings", "FAILED_URLS", "several_versions", "🎉" * 130, "🎉" * 150]
    records = [(n, titles[n - 1], "needs_review" if n in (1, 12, 13) else "completed")
               for n in (*order, *range(5, len(titles) + 1))]
    path = tmp_path / "zip.db"
    db = Database(path)
    batch, ids = seed(db, records)
    more = [save(db, 12, titles[11], "needs_review", text=f"revision {i}") for i in range(4)]
    db.close()
    with start(path) as client:
        single = {tid: client.get(f"/api/transcripts/{tid}/download").content for tid in ids + more}
        z = archive(client.get(f"/api/batches/{batch}/export"))
        files = json.loads(z.read("batch_report.json"))["files"]
        assert len(files) == len(records)
        for (n, *_), tid in zip(records, ids):
            assert z.read(files[video_id(n)]) == single[tid]
        lib = archive(client.post("/api/transcripts/export", json={"ids": ids + more}))
        assert b"5 selected versions" in lib.read("several_versions.txt")
        assert [lib.read(n) for n in lib.namelist() if n not in ("review_warnings.txt", "several_versions.txt")] == [
            single[tid] for tid in ids + more]


@pytest.mark.parametrize("headers", [True, False])
@pytest.mark.parametrize("verified", [True, False])
def test_r4_export_verification_and_n2_version_provenance(tmp_path, headers, verified):
    path = tmp_path / "export.db"
    db = Database(path)
    batch, ids = seed(db, [(1, "Clear", "completed"), (2, "Doubt", "needs_review"),
                           (3, "Old", "needs_review"), (4, "Bad", "rejected")])
    db.execute("UPDATE transcripts SET policy=1 WHERE id=?", (ids[2],))
    db.execute("UPDATE transcripts SET evidence=? WHERE id=?", (json.dumps({"notes": ["CPU fallback"]}), ids[0]))
    alternate = save(db, 2, "Doubt", provenance="unverified")
    db.close()
    with start(path) as client:
        versions = client.get(f"/api/transcripts/{ids[1]}/versions").json()["versions"]
        assert [(v["id"], v["provenance"]) for v in versions] == [(alternate, "unverified"), (ids[1], "original")]
        for tid in ids:
            assert client.put(f"/api/transcripts/{tid}/verified", json={"verified": verified}).is_success
        assert client.get(f"/api/transcripts/{ids[3]}/download").status_code == 409
        batch_zip = archive(client.get(f"/api/batches/{batch}/export?headers={headers}"))
        library = archive(client.post("/api/transcripts/export", json={"ids": ids, "headers": headers}))
        files = json.loads(batch_zip.read("batch_report.json"))["files"]
        assert video_id(4) not in files and "Bad.txt" not in library.namelist()
        for n, tid in enumerate(ids[:3], 1):
            txt = client.get(f"/api/transcripts/{tid}/download?headers={headers}")
            assert txt.content == batch_zip.read(files[video_id(n)]) == library.read(files[video_id(n)])
            assert ("Title:" in txt.text) == headers
            assert ("Checked by a person:" in txt.text) == verified
            assert ("Human verification: unchecked" in txt.text) != verified
            assert ("Automated checks passed" if n == 1 else "NEEDS REVIEW") in txt.text
            assert "Method:" in txt.text and "Warning: Check this note." in txt.text
            if n == 1:
                assert "CPU fallback" in txt.text
            if n == 3:
                assert "earlier version" in txt.text and "original language not confirmed" in txt.text
