"""Local SQLite snapshots. Only accept server-created names in this database's directory."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import file_digest
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class RestoreGate:
    """Keep a restore exclusive across the local server's in-flight API calls."""

    def __init__(self, app):
        self.app = app
        self.active = 0
        self.restoring = False

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        restore = scope["path"].rstrip("/") == "/api/backups/restore"
        if self.restoring or (restore and self.active):
            response = JSONResponse({"detail": "Database busy. Finish other requests and retry."}, 409)
            return await response(scope, receive, send)
        self.active += 1
        if restore:
            self.restoring = True
        try:
            await self.app(scope, receive, send)
        finally:
            self.active -= 1
            if restore:
                self.restoring = False


class Create(BaseModel):
    environment: str


class Confirmation(BaseModel):
    id: str
    confirm: str


NAME = re.compile(r"(\d{8}T\d{12}Z)-(manual|safety)-([a-f0-9]{64})\.sqlite3")
STAMP = "%Y%m%dT%H%M%S%fZ"


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


class Backups:
    def __init__(self, path: Path, start):
        self.path = path
        self.start = start
        self.environment = "Production" if start else "Testing"
        self.folder = path.parent / "backups" / self.environment.lower() / path.name

    def validate(self, db):
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "hotel" not in tables or ("official_books" in tables) != bool(self.start):
            raise HTTPException(409, "Wrong database or environment.")
        if self.start:
            expected = self.start.isoformat()
            if (db.execute("SELECT start_date FROM official_books").fetchall() != [(expected,)]
                    or db.execute("SELECT 1 FROM hotel WHERE start_date != ?", (expected,)).fetchone()):
                raise HTTPException(409, "Production accounting start date mismatch.")
        if (db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or db.execute("PRAGMA foreign_key_check").fetchone()):
            raise HTTPException(409, "Database integrity check failed.")

    def describe(self, path):
        match = NAME.fullmatch(path.name)
        if not match or path.is_symlink() or not path.is_file():
            return None
        try:
            created = datetime.strptime(match[1], STAMP).replace(tzinfo=timezone.utc)
        except ValueError:
            return None
        return dict(id=path.name, created=created.isoformat(), kind=match[2], size=path.stat().st_size)

    def save(self, kind="manual"):
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.folder) as tmp:
            target = Path(tmp) / "snapshot.sqlite3"
            target.touch(mode=0o600)
            with readonly(self.path) as source, closing(sqlite3.connect(target)) as copy:
                source.backup(copy)
                self.validate(copy)
            stamp = datetime.now(timezone.utc).strftime(STAMP)
            saved = self.folder / f"{stamp}-{kind}-{digest(target)}.sqlite3"
            saved.hardlink_to(target)
            return self.describe(saved)

    def restore(self, request):
        if request.confirm != self.environment:
            raise HTTPException(409, "Type the current environment name to confirm.")
        match = NAME.fullmatch(request.id)
        if not match:
            raise HTTPException(404, "Unknown backup.")
        source = self.folder / request.id
        if not self.describe(source):
            raise HTTPException(404, "Backup unavailable.")
        if digest(source) != match[3]:
            raise HTTPException(409, "Backup checksum mismatch. Choose another backup.")
        with readonly(source) as snapshot:
            self.validate(snapshot)
            safety = self.save("safety")
            # SQLite commits the entire destination in one transaction, including in WAL mode.
            with closing(sqlite3.connect(self.path)) as live:
                snapshot.backup(live)
        return dict(safety=safety)


def backup_routes(path, start):
    router = APIRouter(prefix="/api/backups")
    store = Backups(path, start)

    @router.get("")
    def history():
        entries = [store.describe(p) for p in sorted(store.folder.glob("*.sqlite3"), reverse=True)]
        return dict(folder=str(store.folder), items=[e for e in entries if e])

    @router.post("")
    def create(request: Create):
        if request.environment != store.environment:
            raise HTTPException(409, "Environment changed. Reload the page.")
        return store.save()

    @router.post("/restore")
    def restore(request: Confirmation):
        return store.restore(request)

    return router
