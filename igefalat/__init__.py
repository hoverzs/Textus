"""IgeFalatok (Szakács Tamás, igefalat.lutheran.hu) local corpus processing.

Offline-only pipeline: catalog/download -> text extraction -> cleaning and
segmentation -> local SQLite. Nothing here is imported by the app; the raw
corpus and the database live under the git-ignored ``data/raw/igefalat/``.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "raw" / "igefalat"
CORPUS_DIR = DATA_DIR / "corpus"
MANIFEST_PATH = DATA_DIR / "manifest.json"
DB_PATH = DATA_DIR / "igefalat.sqlite3"
BASE_URL = "https://igefalat.lutheran.hu/"
