"""Append-only JSON-lines journal, fsynced before the service answers (§2 durability)."""
import json
import os


class Journal:
    def __init__(self, path):
        self.path = path
        self.f = None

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
        os.replace(tmp, self.path)
        self._fsync_dir()
        if self.f is not None:
            self.f.close()
        self.f = open(self.path, "ab")

    def append(self, entry):
        self.f.write(self._line(entry))
        self.f.flush()
        os.fsync(self.f.fileno())

    @staticmethod
    def _line(entry):
        return (json.dumps(entry, separators=(",", ":")) + "\n").encode("utf-8")

    def _fsync_dir(self):
        fd = os.open(os.path.dirname(self.path) or ".", os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
