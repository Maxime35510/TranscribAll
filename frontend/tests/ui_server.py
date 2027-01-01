"""The application with a mocked YouTube and engine, for the browser interaction tests.

Nothing leaves this computer. Data goes to the folder named by TRANSCRIBALL_DATA, which must be set.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "backend" / "tests")]
if not os.environ.get("TRANSCRIBALL_DATA"):
    sys.exit("Set TRANSCRIBALL_DATA to a scratch folder first.")

import uvicorn  # noqa: E402

from fakes import FakeEngine, FakeProvider  # noqa: E402
from transcriball.captions import Segment  # noqa: E402
from transcriball.errors import PipelineError  # noqa: E402
from transcriball.main import create_app  # noqa: E402



class Provider(FakeProvider):
    def fetch_metadata(self, vid):
        info = super().fetch_metadata(vid)
        if vid == "doneAAAAAAA" and self.metadata_calls.count(vid) > 1:
            info.language = None  # second version has unconfirmed manual captions
        return info


provider = Provider()
provider.add("doneAAAAAAA", title="Complete captions", duration=300)
provider.add("rejectAAAAA", title="Only one sentence recognised", manual=False, duration=300)
for n in range(3):  # these wait for a retry, so their menu offers what can be done to a queued video
    provider.add(f"waitAAAAAA{n}", title=f"Waiting to retry {n}", duration=300)
    provider.errors[f"waitAAAAAA{n}"] = [PipelineError("network", "mocked time-out")] * 50


class Engine(FakeEngine):
    def transcribe(self, audio, **options):
        return {"segments": [Segment(10, 11.3, "This is the only sentence that was recognised.")], "language": "en",
                "duration": 300.0, "warnings": [], "speech": [[5.0, 280.0]],
                "evidence": {"device": "cpu", "preprocessing": "level", "vad": True}}


uvicorn.run(create_app(provider=provider, engine=Engine(), min_interval=0), host="127.0.0.1",
            port=int(sys.argv[1]), log_level="warning", timeout_graceful_shutdown=2)
