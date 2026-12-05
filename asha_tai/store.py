"""Firestore system of record ("mock HMIS") with an append-only BigQuery mirror.

Every write goes to Firestore first (the live loop reads from there) and is then mirrored as
one row into BigQuery table `<collection>` in dataset asha_tai: (id, op, epoch, written_at, data JSON).
Views `<collection>_latest` give the current state for supervisor reports. `epoch` increases on
each "Reset demo data" so reports ignore rows from before the reset (streaming rows cannot be
deleted for ~30 min, so we filter instead of truncating).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Iterable

from google.cloud import bigquery, firestore

from . import config

log = logging.getLogger(__name__)

COLLECTIONS = ["patients", "ashas", "facilities", "doctors", "visits", "referrals", "claims", "actions", "usage", "pending"]
RESETTABLE = [c for c in COLLECTIONS if c != "usage"]
MIRRORED = ["patients", "visits", "referrals", "claims", "actions", "usage"]

_db: firestore.Client | None = None
_bq: bigquery.Client | None = None
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="bq-mirror")
_lock = threading.Lock()


def db() -> firestore.Client:
    global _db
    with _lock:
        if _db is None:
            _db = firestore.Client(project=config.PROJECT or None)
    return _db


def bq() -> bigquery.Client:
    global _bq
    with _lock:
        if _bq is None:
            _bq = bigquery.Client(project=config.PROJECT or None, location=config.BQ_LOCATION)
    return _bq


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def today_ist() -> str:
    ist = dt.timezone(dt.timedelta(hours=5, minutes=30))
    return now().astimezone(ist).date().isoformat()


def _jsonable(o: Any) -> Any:
    if isinstance(o, dt.datetime):
        return o.isoformat()
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if hasattr(o, "isoformat"):
        return o.isoformat()
    return o


def epoch() -> int:
    snap = db().collection("meta").document("demo").get()
    return int((snap.to_dict() or {}).get("epoch", 0)) if snap.exists else 0


_epoch_cache: dict[str, float] = {}


def _cached_epoch() -> int:
    """Epoch for mirror rows; refreshed every 20 s so other instances notice a reset."""
    import time as _t
    if "v" not in _epoch_cache or _t.time() - _epoch_cache.get("t", 0) > 20:
        _epoch_cache["v"] = epoch()
        _epoch_cache["t"] = _t.time()
    return int(_epoch_cache["v"])


def set_epoch(value: int) -> None:
    import time as _t
    db().collection("meta").document("demo").set({"epoch": value, "reset_at": now()}, merge=True)
    _epoch_cache.update(v=value, t=_t.time())


def mirror(collection: str, doc_id: str, data: dict[str, Any], op: str = "upsert") -> None:
    if not config.BQ_MIRROR or collection not in MIRRORED:
        return
    row = {"id": doc_id, "op": op, "epoch": _cached_epoch(), "written_at": now().isoformat(),
           "data": json.dumps(_jsonable(data), ensure_ascii=False)}

    def _send() -> None:
        try:
            errs = bq().insert_rows_json(f"{config.PROJECT}.{config.BQ_DATASET}.{collection}", [row])
            if errs:
                log.warning("bq mirror %s/%s errors: %s", collection, doc_id, errs)
        except Exception as e:  # mirror must never break the live loop
            log.warning("bq mirror %s/%s failed: %s", collection, doc_id, e)

    _pool.submit(_send)


def put(collection: str, doc_id: str, data: dict[str, Any], merge: bool = False) -> dict[str, Any]:
    ref = db().collection(collection).document(doc_id)
    ref.set(data, merge=merge)
    full = ref.get().to_dict() if merge else data
    mirror(collection, doc_id, full)
    return full


def put_many(collection: str, docs: list[dict[str, Any]]) -> None:
    """Write many docs in Firestore batches (max 400 per commit) and mirror them in one BigQuery insert."""
    for i in range(0, len(docs), 400):
        batch = db().batch()
        for d in docs[i:i + 400]:
            batch.set(db().collection(collection).document(d["id"]), d)
        batch.commit()
    mirror_batch(collection, docs)


def update(collection: str, doc_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    ref = db().collection(collection).document(doc_id)
    ref.update(fields)
    full = ref.get().to_dict() or {}
    mirror(collection, doc_id, full)
    return full


def delete(collection: str, doc_id: str, data: dict[str, Any] | None = None) -> None:
    db().collection(collection).document(doc_id).delete()
    mirror(collection, doc_id, data or {}, op="delete")


def get(collection: str, doc_id: str) -> dict[str, Any] | None:
    snap = db().collection(collection).document(doc_id).get()
    return snap.to_dict() if snap.exists else None


def where(collection: str, *filters: tuple[str, str, Any], limit: int | None = None) -> list[dict[str, Any]]:
    q = db().collection(collection)
    for f, op, v in filters:
        q = q.where(filter=firestore.FieldFilter(f, op, v))
    if limit:
        q = q.limit(limit)
    return [d.to_dict() for d in q.stream()]


def all_docs(collection: str) -> list[dict[str, Any]]:
    return [d.to_dict() for d in db().collection(collection).stream()]


def wipe(collections: Iterable[str]) -> int:
    def one(c: str) -> int:
        n = 0
        while True:
            docs = list(db().collection(c).limit(400).stream())
            if not docs:
                return n
            batch = db().batch()
            for d in docs:
                batch.delete(d.reference)
                n += 1
            batch.commit()
            if len(docs) < 400:
                return n

    cols = list(collections)
    with ThreadPoolExecutor(max_workers=len(cols) or 1) as ex:
        return sum(ex.map(one, cols))


def mirror_batch(collection: str, docs: list[dict[str, Any]]) -> None:
    """Mirror many docs in one BigQuery insert (used by the demo reset; one insert per row is too slow)."""
    if not config.BQ_MIRROR or collection not in MIRRORED or not docs:
        return
    ep, at = _cached_epoch(), now().isoformat()
    rows = [{"id": d["id"], "op": "upsert", "epoch": ep, "written_at": at,
             "data": json.dumps(_jsonable(d), ensure_ascii=False)} for d in docs]

    def _send() -> None:
        try:
            errs = bq().insert_rows_json(f"{config.PROJECT}.{config.BQ_DATASET}.{collection}", rows)
            if errs:
                log.warning("bq mirror batch %s errors: %s", collection, errs[:3])
        except Exception as e:
            log.warning("bq mirror batch %s failed: %s", collection, e)

    _pool.submit(_send)


def flush_mirror(timeout: float = 15.0) -> None:
    """Wait for queued BigQuery mirror rows (used by scripts before exiting)."""
    fut = _pool.submit(lambda: None)
    fut.result(timeout=timeout)


def run_query(sql: str, params: list[bigquery.ScalarQueryParameter] | None = None) -> list[dict[str, Any]]:
    job_config = bigquery.QueryJobConfig(query_parameters=params or [],
                                         maximum_bytes_billed=config.BQ_MAX_BYTES_BILLED,
                                         use_query_cache=True)
    rows = bq().query(sql, job_config=job_config).result()
    return [dict(r.items()) for r in rows]
