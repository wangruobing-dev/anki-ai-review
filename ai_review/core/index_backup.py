"""Create a consistent user-requested snapshot of a local SQLite index."""

from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile


def backup_index(source, destination):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source == destination or not source.is_file():
        raise ValueError("invalid_backup_path")
    with NamedTemporaryFile(dir=destination.parent, prefix=".ai-review-", suffix=".sqlite3", delete=False) as temporary:
        draft = Path(temporary.name)
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=5)) as database, \
                closing(sqlite3.connect(draft, timeout=5)) as copy:
            database.backup(copy)
        draft.replace(destination)
    finally:
        draft.unlink(missing_ok=True)
