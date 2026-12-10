"""OS-released process locks, one file per database and purpose.

Saving needs no lock here: SQLite itself makes writers take turns, one transaction at a time.
The unnamed lock covers only opening the database (schema setup and migration). A named lock
stops two runs of the same task, such as two collections, from working on the same rows.
"""

import time
from functools import wraps
from pathlib import Path

POLL_SECONDS = 0.1


class WriterLock:
    def __init__(self, database, name="", wait=0.0):
        suffix = f".{name}.lock" if name else ".lock"
        memory = str(database) in ("", ":memory:")
        self.path = None if memory else Path(str(database) + suffix)
        self.name, self.wait = name, wait
        self.file = None

    def __enter__(self):
        if self.path is None:
            return self
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.file = self.path.open("a+b")
        self.file.seek(0, 2)
        if self.file.tell() == 0:
            self.file.write(b"0")
            self.file.flush()
        deadline = time.monotonic() + self.wait
        while True:
            try:
                self._acquire()
                return self
            except OSError as exc:
                if time.monotonic() >= deadline:
                    self.file.close()
                    what = f"Another {self.name} run" if self.name else "Another program"
                    raise OSError(f"{what} is using this database; retry after it exits") from exc
                time.sleep(POLL_SECONDS)

    def _acquire(self):
        import os

        self.file.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def __exit__(self, *args):
        if self.file:
            self.file.close()


def one_at_a_time(name, *, wait=0.0, only_apply=True):
    """Hold the task lock while a saving run reads, decides and saves.

    The first argument names the database: a path, or settings with `.database`. With
    `only_apply`, a call without `apply=True` is a dry run and takes no lock.
    """

    def decorate(function):
        @wraps(function)
        def run(target, *args, **kwargs):
            if only_apply and not kwargs.get("apply"):
                return function(target, *args, **kwargs)
            with WriterLock(getattr(target, "database", target), name, wait):
                return function(target, *args, **kwargs)

        return run

    return decorate
