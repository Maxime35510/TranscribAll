import pytest

from fakes import FakeEngine, FakeProvider, video_id
from transcriball.config import Settings
from transcriball.db import Database
from transcriball.pipeline import STAGES, Pipeline
from transcriball.urls import canonical_url

FAST_SETTINGS = Settings(request_interval_seconds=0, retry_base_seconds=0, min_free_disk_mb=0)


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setenv("TRANSCRIBALL_DATA", str(tmp_path / "data"))


class Harness:
    def __init__(self, tmp_path):
        self.tmp_path = tmp_path
        self.provider = FakeProvider()
        self.engine = FakeEngine()
        self.db_path = tmp_path / "test.db"
        self.open()

    def open(self):
        """(Re)open the database, as a restarted application would."""
        self.db = Database(self.db_path)
        if not self.db.one("SELECT 1 x FROM settings"):
            self.db.save_settings(FAST_SETTINGS)
        self.pipeline = Pipeline(self.db, self.provider, self.engine, self.tmp_path / "temp",
                                 idle_seconds=0.005, cooldown_base=0, min_interval=0)

    def batch(self, count=1, videos=None, **options):
        ids = videos or [video_id(i) for i in range(count)]
        return self.db.create_batch("Test", {"profile": "balanced", "language": "auto", **options},
                                    [{"video_id": v, "url": canonical_url(v)} for v in ids], [])

    async def drain(self):
        """Run every stage in the foreground until nothing can be claimed."""
        progressed = True
        while progressed:
            progressed = False
            for stage in STAGES:
                item = self.pipeline.claim(stage)
                if item:
                    await self.pipeline.process(stage, item)
                    progressed = True

    def items(self, batch_id):
        return self.db.all("SELECT * FROM items WHERE batch_id=? ORDER BY position", (batch_id,))

    def item(self, batch_id, position=0):
        return self.items(batch_id)[position]

    def status(self, batch_id):
        return self.db.one("SELECT status FROM batches WHERE id=?", (batch_id,))["status"]


@pytest.fixture
def harness(tmp_path):
    h = Harness(tmp_path)
    yield h
    h.db.close()
