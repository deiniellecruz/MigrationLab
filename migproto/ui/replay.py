"""Serve the checked-in examples from an isolated, short-lived evidence store."""

from pathlib import Path
from tempfile import TemporaryDirectory

from .server import serve


def serve_replay(port: int) -> None:
    try:
        with TemporaryDirectory(prefix="migproto-replay-") as temp:
            root = Path(temp)
            runs = root / "runs"
            runs.mkdir()
            serve(host="127.0.0.1", port=port, db=root / "evidence.sqlite",
                  runs_root=runs)
    except KeyboardInterrupt:
        pass
