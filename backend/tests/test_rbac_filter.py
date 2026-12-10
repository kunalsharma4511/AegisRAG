"""RBAC leakage tests against Qdrant's in-memory mode (no server needed)."""
import pytest
from qdrant_client import AsyncQdrantClient, models as qm

from app.core.config import settings
from app.core.roles import normalize_allowed_roles
from app.services.qdrant_store import (
    DENSE_VECTOR, SPARSE_VECTOR, NoAccessError, QdrantStore, build_rbac_filter,
)


def test_filter_is_a_must_matchany_on_allowed_roles():
    f = build_rbac_filter(["employee", "hr"])
    assert f.should is None and f.must_not is None
    (cond,) = f.must
    assert cond.key == "allowed_roles"
    assert sorted(cond.match.any) == ["employee", "hr"]


def test_unknown_roles_are_stripped_and_empty_is_denied():
    assert build_rbac_filter(["hr", "superuser"]).must[0].match.any == ["hr"]
    with pytest.raises(NoAccessError):
        build_rbac_filter([])
    with pytest.raises(NoAccessError):
        build_rbac_filter(["superuser"])


def _dense(i: int) -> list[float]:
    v = [0.0] * settings.dense_dim
    v[i] = 1.0
    return v


@pytest.fixture
async def store():
    s = QdrantStore(client=AsyncQdrantClient(":memory:"), collection="test_docs")
    await s.ensure_collection()
    docs = [
        ("doc-hr", "salary_bands.pdf", ["hr"]),
        ("doc-eng", "runbook.md", ["engineering"]),
        ("doc-all", "handbook.pdf", ["employee", "hr", "engineering"]),
    ]
    points = [
        qm.PointStruct(
            id=i + 1,
            vector={DENSE_VECTOR: _dense(i), SPARSE_VECTOR: qm.SparseVector(indices=[1, 2], values=[1.0, 1.0])},
            payload={"doc_id": d, "filename": f, "page_number": 1, "allowed_roles": normalize_allowed_roles(r)},
        )
        for i, (d, f, r) in enumerate(docs)
    ]
    await s.client.upsert("test_docs", points=points, wait=True)
    yield s
    await s.client.close()


async def _search(store: QdrantStore, roles: list[str]) -> set[str]:
    pts = await store.hybrid_search(_dense(0), [1, 2], [1.0, 1.0], roles, limit=10)
    return {p.payload["doc_id"] for p in pts}


async def test_employee_never_sees_hr_or_engineering_chunks(store):
    assert await _search(store, ["employee"]) == {"doc-all"}


async def test_hr_sees_hr_and_shared_only(store):
    assert await _search(store, ["hr", "employee"]) == {"doc-hr", "doc-all"}


async def test_engineering_sees_engineering_and_shared_only(store):
    assert await _search(store, ["engineering"]) == {"doc-eng", "doc-all"}


async def test_admin_sees_everything(store):
    assert await _search(store, ["admin"]) == {"doc-hr", "doc-eng", "doc-all"}


async def test_no_roles_returns_nothing(store):
    assert await _search(store, []) == set()
    assert await _search(store, ["not-a-role"]) == set()


async def test_delete_by_doc_id_hard_deletes(store):
    assert await store.count_by_doc_id("doc-hr") == 1
    await store.delete_by_doc_id("doc-hr")
    assert await store.count_by_doc_id("doc-hr") == 0
    assert "doc-hr" not in await _search(store, ["admin"])


async def test_set_allowed_roles_changes_visibility_without_reembedding(store):
    assert "doc-all" in await _search(store, ["employee"])
    await store.set_allowed_roles("doc-all", normalize_allowed_roles(["hr"]))
    assert await _search(store, ["employee"]) == set()
    assert "doc-all" in await _search(store, ["hr"])


async def test_reingest_swaps_versions_without_a_gap(store):
    def pt(pid, run):
        return qm.PointStruct(
            id=pid,
            vector={DENSE_VECTOR: _dense(5), SPARSE_VECTOR: qm.SparseVector(indices=[1], values=[1.0])},
            payload={"doc_id": "doc-v", "filename": "v.md", "page_number": 1,
                     "allowed_roles": ["admin", "employee"], "run_id": run},
        )
    await store.upsert_points([pt(100, "old"), pt(101, "old")])
    await store.upsert_points([pt(102, "new")])
    assert await store.count_by_doc_id("doc-v") == 3          # both versions briefly coexist
    await store.delete_other_runs("doc-v", "new")
    assert await store.count_by_doc_id("doc-v") == 1
    await store.delete_run("doc-v", "new")                    # rollback path
    assert await store.count_by_doc_id("doc-v") == 0
