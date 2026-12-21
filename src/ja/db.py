import os
import re
import sqlite3
import sys
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote

SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def data_root():
    return Path(os.environ.get("JA_DATA_HOME", "~/job-apply-data")).expanduser()


def candidate_root(candidate, *, create=False):
    if not candidate or len(candidate) > 64 or not SLUG.fullmatch(candidate):
        raise ValueError("Provide a candidate ID using lowercase letters, digits and hyphens.")
    root = data_root()
    candidates = root / "candidates"
    folder = candidates / candidate
    for path in (root, candidates, folder):
        if path.is_symlink():
            raise ValueError(f"Candidate data directories must be local paths: {path}")
        if create:
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
        elif not path.is_dir():
            raise ValueError(f"Candidate {candidate} has no local profile.")
    return folder


@contextmanager
def transaction(folder, *, create=False):
    path = folder / "profile.db"
    if path.is_symlink() or (not create and not path.is_file()):
        raise ValueError("Candidate database is unavailable.")
    previous = os.umask(0o077)
    try:
        connection = sqlite3.connect(path, timeout=60, isolation_level=None)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("BEGIN IMMEDIATE")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            migrations = (
                "0001_init.sql",
                "0002_workflow.sql",
                "0003_role_family.sql",
                "0004_submissions.sql",
                "0005_autonomy.sql",
                "0006_mail.sql",
                "0007_web.sql",
                "0008_forms.sql",
                "0009_call_times.sql",
                "0010_form_episodes.sql",
            )
            if version > len(migrations):
                raise ValueError(f"Unsupported database schema version {version}.")
            for number, filename in enumerate(migrations[version:], start=version + 1):
                migration = files("ja").joinpath("migrations", filename).read_text("utf-8")
                for statement in migration.split(";"):
                    if statement.strip():
                        connection.execute(statement)
                connection.execute(f"PRAGMA user_version = {number}")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()
    finally:
        os.umask(previous)


@contextmanager
def reading(folder):
    """Read only: never waits for (or holds) the writer's lock, so a page that only shows data
    is not held up while a job search saves what it found (the database keeps a write-ahead
    log, so readers see the last saved state)."""
    path = folder / "profile.db"
    if path.is_symlink() or not path.is_file():
        raise ValueError("Candidate database is unavailable.")
    connection = sqlite3.connect(f"file:{quote(path.resolve().as_posix())}?mode=ro", uri=True,
                                 timeout=60)
    try:
        connection.row_factory = sqlite3.Row
        yield connection
    finally:
        connection.close()


class Busy(RuntimeError):
    """Another Rolecraft process is changing candidate data."""


def _lock_now(handle):
    """Take the lock file without waiting: BlockingIOError when another process holds it.
    flock on macOS and Linux; on Windows a lock on the file's first byte (msvcrt), which
    Windows also releases when the process exits."""
    if sys.platform == "win32":
        import msvcrt  # noqa: PLC0415

        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise BlockingIOError(str(error)) from error
        return
    import fcntl  # noqa: PLC0415

    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def exclusive():
    """One writer at a time across agents and the scheduler (released when the process exits)."""
    root = data_root()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = open(root / ".rolecraft.lock", "a+")  # noqa: SIM115
    try:
        try:
            _lock_now(handle)
        except BlockingIOError as error:
            raise Busy(
                "Another Rolecraft run is already working (another chat, agent or the schedule). "
                "Wait for it to finish, then try again."
            ) from error
        yield
    finally:
        handle.close()
