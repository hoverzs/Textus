"""Előkészítés: az IgeFalatok-segédanyag artifact privát Supabase Storage-feltöltése.

Ugyanaz a minta, mint `scripts/setup_ruf_bible_storage.py` (kis fájl, egy
kérésben feltölthető) és `setup_commentary_database_storage.py` (feltöltés
előtti szigorú validálás, utána visszatöltés és SHA-256-összevetés).

Alapértelmezésben SEMMIT nem tölt fel: csak validálja a helyi
`data/generated/igefalat_aids.sqlite3` fájlt, és kiírja a runtime-hoz
szükséges `[igefalat_database]` secrets-blokkot. Feltöltés csak az
explicit `--upload` kapcsolóval történik, a már meglévő Supabase-kliens
konfigurációjával (új kulcs nem kell).

    python -I scripts/setup_igefalat_database_storage.py            # csak ellenőrzés
    python -I scripts/setup_igefalat_database_storage.py --upload   # privát bucketbe
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from textus_kb import igefalat_runtime as runtime  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--db", default=str(runtime.DEFAULT_DATABASE_PATH))
    p.add_argument("--bucket", default=runtime.DEFAULT_STORAGE_BUCKET)
    p.add_argument("--object", default=runtime.DEFAULT_STORAGE_OBJECT)
    p.add_argument("--upload", action="store_true")
    args = p.parse_args()

    db_path = Path(args.db)
    status = runtime._validate_database(db_path, strict=True)  # noqa: SLF001 - same strict check as download
    if not status.available:
        raise SystemExit(f"A helyi artifact nem érvényes: {status.reason} {status.detail}")
    sha256 = runtime.sha256_file(db_path)
    print(f"Helyi artifact rendben: {db_path} ({db_path.stat().st_size / 1e6:.1f} MB), sha256={sha256}")
    print("\n[igefalat_database]")
    print(f'storage_bucket = "{args.bucket}"')
    print(f'storage_object = "{args.object}"')
    print(f'database_sha256 = "{sha256}"')
    if not args.upload:
        print("\nFeltöltés nem történt (--upload nélkül).")
        return

    from supabase_client import get_supabase_client

    storage = get_supabase_client().storage
    if args.bucket not in {b.id for b in storage.list_buckets()}:
        storage.create_bucket(args.bucket, options={"public": False})
        print(f"Bucket létrehozva: {args.bucket} (privát)")
    elif getattr(storage.get_bucket(args.bucket), "public", False):
        raise SystemExit(f"BIZTONSÁGI LEÁLLÁS: a(z) '{args.bucket}' bucket publikus.")
    with db_path.open("rb") as f:
        storage.from_(args.bucket).upload(
            args.object, f, file_options={"content-type": "application/octet-stream", "upsert": "true"})
    downloaded = storage.from_(args.bucket).download(args.object)
    if hashlib.sha256(downloaded).hexdigest() != sha256:
        raise SystemExit("A visszatöltött objektum SHA-256-ja eltér a helyitől.")
    print("Feltöltés és visszaellenőrzés kész.")


if __name__ == "__main__":
    main()
