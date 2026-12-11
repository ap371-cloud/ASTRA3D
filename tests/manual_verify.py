"""Run one model adapter's verify() outside the job queue.

The single-worker queue would put this behind a multi-GB download; the probe
itself is self-contained, so it gets its own process for the test report.
"""

import json
import sys
import time

from astra3d.config import load_settings
from astra3d.inference.runtime import InferenceRuntime
from astra3d.models.registry import ModelRegistry


class ConsoleCtx:
    id = "manual_verify"

    class job:
        state = "GENERATING"

    def log(self, message):
        print(f"[log] {message}", flush=True)

    def stage(self, state, message, progress=None):
        print(f"[stage] {message} ({progress})", flush=True)

    def progress(self, pct, message):
        print(f"[{pct:3d}%] {message}", flush=True)

    def check_cancelled(self):
        return None


def main() -> int:
    model_id = sys.argv[1] if len(sys.argv) > 1 else "u2net"
    settings = load_settings()
    registry = ModelRegistry(settings, InferenceRuntime(settings))
    adapter = registry.adapter(model_id)
    started = time.time()
    result = adapter.verify(ConsoleCtx())
    result["_wall_seconds"] = round(time.time() - started, 2)
    print("ASTRA_VERIFY " + json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
