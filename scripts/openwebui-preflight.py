"""Validate a disposable file/SQLite probe without opening or changing private records."""
import os
import sqlite3
import tempfile
from pathlib import Path

def probe_data_directory(path: Path, *, sqlite_required: bool = True) -> None:
    path.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".webui-probe-", dir=path) as temp:
        root = Path(temp)
        source = root / "source"
        destination = root / "destination"
        source.write_bytes(b"stack-probe")
        source.rename(destination)
        if destination.read_bytes() != b"stack-probe":
            raise RuntimeError("Persistent storage readback failed")
        if not sqlite_required:
            return
        with sqlite3.connect(root / "probe.db", timeout=0) as a, sqlite3.connect(root / "probe.db", timeout=0) as b:
            a.execute("CREATE TABLE probe(value TEXT)")
            a.commit()
            a.execute("BEGIN IMMEDIATE")
            a.execute("INSERT INTO probe VALUES ('ok')")
            try:
                b.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower():
                    raise
            else:
                b.rollback()
                raise RuntimeError("SQLite writer locking failed")
            a.commit()
            if b.execute("SELECT value FROM probe").fetchone() != ("ok",):
                raise RuntimeError("SQLite readback failed")

def existing_local_user(path: Path) -> bool:
    database = path / "webui.db"
    if not database.is_file():
        return False
    # Read-only: a failed login or bad migration must not trigger a reset.
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='user'").fetchone():
            return False
        return bool(db.execute('SELECT 1 FROM "user" LIMIT 1').fetchone())

def main() -> None:
    path = Path(os.environ["DATA_DIR"])
    external = bool(os.getenv("DATABASE_URL"))
    probe_data_directory(path, sqlite_required=not external)
    if external or not existing_local_user(path):
        if not (os.getenv("WEBUI_ADMIN_EMAIL") and os.getenv("WEBUI_ADMIN_PASSWORD")):
            raise RuntimeError("Supply private WEBUI_ADMIN_EMAIL and WEBUI_ADMIN_PASSWORD for bootstrap/external database; never expose initial signup")
        if len(os.environ["WEBUI_ADMIN_PASSWORD"]) < 16:
            raise RuntimeError("Use a bootstrap password of at least 16 characters")
    print("Open WebUI data write/read and applicable SQLite lock probe passed; durability remains unverified.", flush=True)

if __name__ == "__main__":
    main()
