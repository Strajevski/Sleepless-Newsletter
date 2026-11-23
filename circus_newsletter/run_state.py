"""Small, redacted journals for scheduled pipeline runs."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from circus_newsletter.settings import data_directory


def record_run(root: Path, stage: str, *, success: bool) -> None:
    if stage not in {"intake", "delivery"}:
        raise ValueError("Unknown run stage")
    path = data_directory(root) / "state" / "runs" / f"{stage}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    value = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    now = datetime.now(timezone.utc).isoformat()
    value["latest_run_at"] = now
    value["latest_run_status"] = "success" if success else "failed"
    value["latest_success_at" if success else "latest_failure_at"] = now
    handle, temporary = tempfile.mkstemp(prefix=".run-", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as output:
            json.dump(value, output, indent=2)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
