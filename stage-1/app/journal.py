"""Append-only JSON-lines journal, fsynced before the service answers (§2 durability)."""
import json
import os
import threading


class Journal:
    def __init__(self, path):
        self.path = path
        self.f = None
        # group commit: appends are counted under the service lock; one fsync outside it
        # makes every entry written before it durable.
        self.cond = threading.Condition()
        self.written = 0
        self.synced = 0
        self.syncing = False

    def load(self):
        """Read every complete entry; drop a torn final line left by a kill mid-write."""
        entries = []
        if not os.path.exists(self.path):
            return entries
        with open(self.path, "rb") as f:
            data = f.read()
        for line in data.split(b"\n"):
            if not line.strip():
                continue
            try:
                entries.append(json.loads(line.decode("utf-8")))
            except ValueError:
                break  # torn tail: its request was never answered
        return entries

    def restart(self, first_entry):
        """Atomically replace the journal with one entry (reset, import or snapshot)."""
        tmp = self.path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(self._line(first_entry))
            f.flush()
            os.fsync(f.fileno())
        with self.cond:
            while self.syncing:  # never close the file under a running fsync
                self.cond.wait()
            os.replace(tmp, self.path)
            self._fsync_dir()
            if self.f is not None:
                self.f.close()
            self.f = open(self.path, "ab")
            self.written += 1
            self.synced = self.written
            self.cond.notify_all()

    def append(self, entry):
        """Write one entry (caller holds the service lock). Durable after wait_durable()."""
        self.f.write(self._line(entry))
        self.f.flush()
        self.written += 1
        return self.written

    def wait_durable(self, seq):
        """Return once every entry up to `seq` is fsynced. Call without the service lock."""
        with self.cond:
            while self.synced < seq:
                if self.syncing:
                    self.cond.wait()
                    continue
                self.syncing = True
                target = self.written
                fd = self.f.fileno()
                self.cond.release()
                ok = False
                try:
                    os.fsync(fd)
                    ok = True
                finally:
                    self.cond.acquire()
                    self.syncing = False
                    if ok and target > self.synced:
                        self.synced = target
                    self.cond.notify_all()

    @staticmethod
    def _line(entry):
        return (json.dumps(entry, separators=(",", ":")) + "\n").encode("utf-8")

    def _fsync_dir(self):
        fd = os.open(os.path.dirname(self.path) or ".", os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
