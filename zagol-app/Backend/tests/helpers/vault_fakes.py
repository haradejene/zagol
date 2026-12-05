"""In-memory S3 and vault session doubles for unit & canary tests without Docker/MinIO."""

# ruff: noqa: N803

from __future__ import annotations

import io
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from botocore.exceptions import ClientError
from fastapi import FastAPI, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql import Delete, Insert, Select
from sqlalchemy.sql.elements import BinaryExpression

from app.auth.rbac import Principal, Roles, optional_principal
from app.core.resources import Resources
from app.core.time import utcnow
from app.db.models.audit import AuditLog
from app.db.models.vault import Case, ChainReceipt, EvidenceItem


class _S3Paginator:
    def __init__(self, s3: InMemoryS3) -> None:
        self._s3 = s3

    def paginate(self, *, Bucket: str, Prefix: str = "") -> list[dict[str, Any]]:
        return [self._s3.list_objects_v2(Bucket=Bucket, Prefix=Prefix)]


class InMemoryS3:
    """Minimal boto3-compatible S3 mock storing ciphertext objects purely in RAM."""

    def __init__(self) -> None:
        self.buckets: dict[str, dict[str, bytes]] = {}
        self.fail_next_delete = False
        self.fail_next_put = False

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, **_kw: Any) -> dict[str, Any]:
        if self.fail_next_put:
            self.fail_next_put = False
            raise ClientError(
                {"Error": {"Code": "InternalError", "Message": "synthetic s3 put error"}},
                "PutObject",
            )
        self.buckets.setdefault(Bucket, {})[Key] = bytes(Body)
        return {"ETag": "synthetic"}

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        bucket = self.buckets.get(Bucket, {})
        if Key not in bucket:
            raise ClientError(
                {"Error": {"Code": "NoSuchKey", "Message": "The specified key does not exist."}},
                "GetObject",
            )
        return {"Body": io.BytesIO(bucket[Key])}

    def delete_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        if self.fail_next_delete:
            self.fail_next_delete = False
            raise ClientError(
                {"Error": {"Code": "InternalError", "Message": "synthetic s3 delete error"}},
                "DeleteObject",
            )
        self.buckets.get(Bucket, {}).pop(Key, None)
        return {}

    def delete_objects(self, *, Bucket: str, Delete: dict[str, Any]) -> dict[str, Any]:
        if self.fail_next_delete:
            self.fail_next_delete = False
            raise ClientError(
                {"Error": {"Code": "InternalError", "Message": "synthetic s3 batch delete error"}},
                "DeleteObjects",
            )
        bucket = self.buckets.get(Bucket, {})
        for obj in Delete.get("Objects", []):
            bucket.pop(obj["Key"], None)
        return {}

    def list_objects_v2(self, *, Bucket: str, Prefix: str = "") -> dict[str, Any]:
        bucket = self.buckets.get(Bucket, {})
        contents = [
            {"Key": k, "Size": len(v)} for k, v in sorted(bucket.items()) if k.startswith(Prefix)
        ]
        return {"Contents": contents, "IsTruncated": False}

    def get_paginator(self, name: str) -> _S3Paginator:
        assert name == "list_objects_v2"
        return _S3Paginator(self)

    def all_bytes(self) -> list[tuple[str, bytes]]:
        return [(k, v) for bucket in self.buckets.values() for k, v in bucket.items()]

    def close(self) -> None:
        return None


@dataclass
class VaultMemoryStore:
    cases: dict[uuid.UUID, Case] = field(default_factory=dict)
    items: dict[uuid.UUID, EvidenceItem] = field(default_factory=dict)
    receipts: dict[uuid.UUID, ChainReceipt] = field(default_factory=dict)
    audits: list[dict[str, Any]] = field(default_factory=list)

    def dump_text(self) -> str:
        lines: list[str] = []
        for c in self.cases.values():
            lines.append(
                f"cases:{c.id}:{c.user_id}:{c.title_ct!r}:{c.status}:{c.genesis_hash}:{c.last_chain_hash}:{c.next_seq}"
            )
        for it in self.items.values():
            lines.append(
                f"items:{it.id}:{it.case_id}:{it.user_id}:{it.seq}:{it.ciphertext_ref}:"
                f"{it.wrapped_item_key!r}:{it.sender_ct!r}:{it.sender_tag!r}:"
                f"{it.category}:{it.severity}:{it.reason_codes}:{it.item_hash}:{it.chain_hash}:{it.mime}"
            )
        for r in self.receipts.values():
            lines.append(
                f"receipts:{r.id}:{r.case_id}:{r.seq}:{r.chain_hash}:{r.signature!r}:{r.key_id}"
            )
        for a in self.audits:
            lines.append(f"audit:{a}")
        return "\n".join(lines)


class _Result:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalar_one_or_none(self) -> Any:
        if not self._rows:
            return None
        row = self._rows[0]
        return row[0] if isinstance(row, tuple) else row

    def scalar_one(self) -> Any:
        row = self._rows[0]
        return row[0] if isinstance(row, tuple) else row

    def all(self) -> list[Any]:
        return list(self._rows)

    def scalars(self) -> _Result:
        return self


def _extract_eq_filters(stmt: Any) -> dict[str, tuple[str, Any]]:
    filters: dict[str, tuple[str, Any]] = {}
    for clause in getattr(stmt, "_where_criteria", ()):
        if isinstance(clause, BinaryExpression):
            col_name = getattr(clause.left, "key", None)
            op_name = getattr(clause.operator, "__name__", "")
            val = getattr(clause.right, "value", None)
            if col_name is not None:
                filters[f"{col_name}:{op_name}"] = (op_name, val)
    return filters


def _matches_row(row: Any, stmt: Any) -> bool:
    for clause in getattr(stmt, "_where_criteria", ()):
        if not isinstance(clause, BinaryExpression):
            continue
        col = getattr(clause.left, "key", None)
        op = getattr(clause.operator, "__name__", "")
        val = getattr(clause.right, "value", None)
        if col is None:
            continue
        actual = getattr(row, col)
        if op == "eq" and actual != val:
            return False
        if op == "ge" and not (actual >= val):
            return False
        if op == "le" and not (actual <= val):
            return False
    return True


class InMemoryVaultSession:
    """AsyncSession-compatible test double covering the ORM queries of `app/vault/service.py`."""

    def __init__(self, store: VaultMemoryStore) -> None:
        self.store = store
        self._pending: list[Any] = []
        self.force_integrity_error = False

    def add(self, obj: Any) -> None:
        self._pending.append(obj)

    async def get(self, model: type[Any], pk: uuid.UUID) -> Any:
        if model is Case:
            return self.store.cases.get(pk)
        if model is EvidenceItem:
            return self.store.items.get(pk)
        if model is ChainReceipt:
            return self.store.receipts.get(pk)
        return None

    async def flush(self) -> None:
        if self.force_integrity_error:
            self.force_integrity_error = False
            raise IntegrityError("synthetic", {}, Exception("uq_evidence_items_case_id_seq"))
        now = utcnow()
        for obj in self._pending:
            if isinstance(obj, Case):
                if getattr(obj, "created_at", None) is None:
                    obj.created_at = now
                obj.updated_at = now
                self.store.cases[obj.id] = obj
            elif isinstance(obj, EvidenceItem):
                for existing in self.store.items.values():
                    if (
                        existing.case_id == obj.case_id
                        and existing.seq == obj.seq
                        and existing.id != obj.id
                    ):
                        raise IntegrityError("uq", {}, Exception("uq_evidence_items_case_id_seq"))
                if getattr(obj, "created_at", None) is None:
                    obj.created_at = now
                self.store.items[obj.id] = obj
            elif isinstance(obj, ChainReceipt):
                self.store.receipts[obj.id] = obj
        self._pending.clear()

    async def refresh(self, obj: Any) -> None:
        if isinstance(obj, Case):
            obj.updated_at = utcnow()

    async def commit(self) -> None:
        await self.flush()

    async def rollback(self) -> None:
        self._pending.clear()

    async def execute(self, stmt: Any) -> _Result:
        if isinstance(stmt, Insert) and stmt.table.name == AuditLog.__tablename__:
            values = {k: getattr(v, "value", v) for k, v in stmt._values.items()}
            self.store.audits.append(values)
            return _Result([])

        if isinstance(stmt, Delete):
            tname = stmt.table.name
            if tname == Case.__tablename__:
                to_del = [cid for cid, c in self.store.cases.items() if _matches_row(c, stmt)]
                for cid in to_del:
                    del self.store.cases[cid]
                    for iid in [k for k, v in self.store.items.items() if v.case_id == cid]:
                        del self.store.items[iid]
                    for rid in [k for k, v in self.store.receipts.items() if v.case_id == cid]:
                        del self.store.receipts[rid]
                return _Result([])
            if tname == EvidenceItem.__tablename__:
                to_del = [iid for iid, it in self.store.items.items() if _matches_row(it, stmt)]
                for iid in to_del:
                    del self.store.items[iid]
                return _Result([])

        if isinstance(stmt, Select):
            cols = stmt.column_descriptions
            entities = [c.get("entity") for c in cols]
            expr_sql = str(stmt)

            # Case list with count outerjoin
            if Case in entities and len(entities) == 2:
                matched = [c for c in self.store.cases.values() if _matches_row(c, stmt)]
                matched.sort(key=lambda c: (c.created_at or datetime.min, c.id), reverse=True)
                rows = [
                    (c, sum(1 for it in self.store.items.values() if it.case_id == c.id))
                    for c in matched
                ]
                return _Result(rows[: stmt._limit] if stmt._limit else rows)

            # COUNT(evidence_items.id)
            if "count(" in expr_sql.lower() and "evidence_items" in expr_sql.lower():
                matched_items = [it for it in self.store.items.values() if _matches_row(it, stmt)]
                return _Result([len(matched_items)])

            if Case in entities:
                matched_cases = [c for c in self.store.cases.values() if _matches_row(c, stmt)]
                return _Result(matched_cases)

            if EvidenceItem in entities:
                matched_it = [it for it in self.store.items.values() if _matches_row(it, stmt)]
                matched_it.sort(key=lambda it: it.seq)
                return _Result(matched_it[: stmt._limit] if stmt._limit else matched_it)

            if ChainReceipt in entities:
                matched_rec = [r for r in self.store.receipts.values() if _matches_row(r, stmt)]
                matched_rec.sort(key=lambda r: r.seq)
                return _Result(matched_rec)

        return _Result([])


def install_vault_fakes(
    app: FastAPI,
    *,
    bucket: str = "zagol-evidence",
    user_id: uuid.UUID | None = None,
) -> tuple[VaultMemoryStore, InMemoryS3, dict[str, uuid.UUID | None]]:
    """Install in-memory DB, S3, and switchable user principal on `app` for ASGI tests."""
    from app.auth.deps import get_db, get_resources

    store = VaultMemoryStore()
    s3 = InMemoryS3()
    active_user: dict[str, uuid.UUID | None] = {"user_id": user_id}

    async def _override_db() -> AsyncIterator[InMemoryVaultSession]:
        sess = InMemoryVaultSession(store)
        try:
            yield sess
        except BaseException:
            await sess.rollback()
            raise
        else:
            await sess.commit()

    def _override_resources() -> Resources:
        return Resources(engine=None, redis=None, s3=s3, bucket=bucket)  # type: ignore[arg-type]

    async def _override_principal(request: Request) -> Principal | None:
        raw = request.headers.get("x-test-user-id")
        uid = uuid.UUID(raw) if raw else active_user["user_id"]
        if uid is None:
            return None
        return Principal(
            user_id=uid,
            session_id=uuid.uuid4(),
            tier=1,
            language="en",
            mfa_verified_at=None,
            roles=Roles(),
        )

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_resources] = _override_resources
    app.dependency_overrides[optional_principal] = _override_principal
    return store, s3, active_user
