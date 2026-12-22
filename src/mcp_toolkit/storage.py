"""Small file helpers shared by the servers."""

import json
import os
import shutil
import tempfile
from collections.abc import Iterable
from datetime import UTC, datetime
from importlib.resources import as_file, files
from pathlib import Path
from typing import Any


def utc_now() -> datetime:
    return datetime.now(UTC)


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_atomic(path: Path, value: Any) -> None:
    """Write to a temporary file and rename it, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def append_line(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def data_dir(env_name: str, package: str, names: Iterable[str]) -> Path:
    """Folder a server reads and writes: $env_name, or ./data/<package> when it is not set.

    With SEED_SAMPLE_DATA=1, missing files are created from the sample data in the package.
    Existing files are never overwritten.
    """
    folder = Path(os.environ.get(env_name) or Path("data") / package)
    if os.environ.get("SEED_SAMPLE_DATA") == "1":
        folder.mkdir(parents=True, exist_ok=True)
        for name in names:
            if not (folder / name).exists():
                with as_file(files("mcp_toolkit") / package / "data" / name) as sample:
                    shutil.copyfile(sample, folder / name)
    return folder
