"""Deterministic 30-document QA sample, stratified by format, variant and era."""

from __future__ import annotations

import hashlib

QUOTAS = {"odt": 10, "rtf": 6, "doc": 5, "txt": 3, "sxw": 2, "htm": 1}
VARIANT_PICKS = ("limitált", "Textus-SWORD", "Utántöltés", "Magassy-anyag")


def pick_sample(documents: list[dict], size: int = 30) -> list[dict]:
    def rank(d: dict) -> str:
        return hashlib.sha1(("qa1:" + d["doc_id"]).encode()).hexdigest()

    chosen: list[dict] = []
    for marker in VARIANT_PICKS:
        hit = sorted((d for d in documents if f" - {marker}" in d["doc_key"]), key=rank)
        if hit:
            chosen.append(hit[0])
    for fmt, quota in QUOTAS.items():
        pool = sorted((d for d in documents if d["format"] == fmt and d not in chosen), key=rank)
        have = sum(1 for d in chosen if d["format"] == fmt)
        chosen.extend(pool[: max(0, quota - have)])
    rest = sorted((d for d in documents if d not in chosen), key=rank)
    chosen.extend(rest[: max(0, size - len(chosen))])
    return chosen[:size]
