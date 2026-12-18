"""Small local JSONL journal. Writers hold the store's sidecar lock."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def commit(path: Path, event: dict | None) -> None:
    """Publish either an appended snapshot or an empty reset atomically.

    Copying the existing file costs O(log size), acceptable for this dataset.
    A failed write cannot leave a partial JSON line in the live journal.
    """
    previous = path.read_bytes() if event is not None and path.exists() else b""
    with NamedTemporaryFile(dir=path.parent, prefix=".alcovia-", delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        with temp_path.open("wb") as output:
            if event is not None:
                output.write(previous)
                if previous and not previous.endswith(b"\n"):
                    output.write(b"\n")
                output.write((json.dumps(event, allow_nan=False) + "\n").encode())
            output.flush()
            os.fsync(output.fileno())
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)
