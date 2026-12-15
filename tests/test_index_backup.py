import sqlite3

import pytest

from ai_review.core.index_backup import backup_index


def test_backup_is_an_independent_database_and_rejects_self(tmp_path):
    source, destination = tmp_path / "live.sqlite3", tmp_path / "backup.sqlite3"
    live = sqlite3.connect(source)
    try:
        with live:
            live.execute("CREATE TABLE sample (data TEXT)")
            live.execute("INSERT INTO sample VALUES ('before backup')")
        backup_index(source, destination)
        with live:
            live.execute("UPDATE sample SET data = 'after backup'")
        copied = sqlite3.connect(destination)
        try:
            assert copied.execute("SELECT data FROM sample").fetchone() == ("before backup",)
        finally:
            copied.close()
        with pytest.raises(ValueError, match="invalid_backup_path"):
            backup_index(source, source)
    finally:
        live.close()
