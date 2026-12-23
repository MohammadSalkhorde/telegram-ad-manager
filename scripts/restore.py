"""Restore a backup (stop the bot first):  python -m scripts.restore <backup.db>"""
import shutil
import sqlite3
import sys
from pathlib import Path

from config import Settings


def restore(backup: Path, target: Path) -> Path | None:
    if not backup.is_file():
        raise SystemExit("backup file not found")
    check = sqlite3.connect(backup)
    try:
        if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SystemExit("backup is corrupted")
        check.execute("SELECT 1 FROM alembic_version")
    finally:
        check.close()
    saved = None
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        saved = target.with_name(target.name + ".before-restore")
        source, copy = sqlite3.connect(target), sqlite3.connect(saved)
        try:
            source.backup(copy)
        finally:
            source.close()
            copy.close()
    for suffix in ("-wal", "-shm"):
        Path(f"{target}{suffix}").unlink(missing_ok=True)
    shutil.copyfile(backup, target)
    return saved


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    saved = restore(Path(sys.argv[1]), Settings().db_file)
    print(f"restored. previous database: {saved}")
