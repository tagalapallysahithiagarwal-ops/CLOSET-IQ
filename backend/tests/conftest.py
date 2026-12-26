"""Keep API tests isolated from the developer's local demo database."""
import os
from pathlib import Path

test_db = Path("/private/tmp/closet-iq-tests.sqlite3")
for suffix in ("", "-shm", "-wal"):
    candidate = Path(str(test_db) + suffix)
    if candidate.exists():
        candidate.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{test_db}"
