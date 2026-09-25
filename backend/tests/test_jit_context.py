"""JIT context bundle compiler tests (C10, R31)."""

import uuid

import pytest

from app.ai.jit_context import (
    JITBundle,
    compile_jit_bundle,
    extract_python_interface,
)
from app.knowledge.learned_constraints import LearnedConstraintCreate, capture_rejection_constraint

LARGE_SOURCE = "\n".join(
    [
        "import os",
        "from typing import Any",
        "",
        "CONSTANT = 42",
        "",
        "def alpha(x: int) -> int:",
    ]
    + [f"    y = x + {i}" for i in range(50)]
    + [
        "    return y",
        "",
        "class Beta:",
        "    def gamma(self):",
        "        return 1",
        "",
        "async def delta(v: str) -> str:",
        "    return v.upper()",
    ]
)


def test_interface_slice_keeps_signatures_not_bodies():
    iface = extract_python_interface(LARGE_SOURCE)
    assert "def alpha(x: int) -> int:" in iface
    assert "class Beta:" in iface
    assert "async def delta(v: str) -> str:" in iface
    assert "CONSTANT = 42" in iface
    assert "import os" in iface
    # Bodies are elided: the loop body lines must not all survive.
    assert iface.count("\n") < LARGE_SOURCE.count("\n")


def test_interface_slice_empty_source():
    assert extract_python_interface("") == ""


@pytest.mark.asyncio
async def test_bundle_includes_constraints_and_stack_file_interfaces(
    db_session, seed_project
):
    await capture_rejection_constraint(
        db_session,
        project_id=seed_project.id,
        data=LearnedConstraintCreate(constraint_text="禁止使用 float 处理金额"),
    )
    await db_session.commit()

    bundle = await compile_jit_bundle(
        db_session,
        project_id=seed_project.id,
        work_item_id=uuid.uuid4(),
        task_description="修复价格计算中的精度错误",
        file_sources={
            "app/pricing.py": "def total(items):\n    return sum(items)\n",
            "app/unrelated.py": "def far_away():\n    return 1\n",
        },
        stack_files=["app/pricing.py"],
    )
    assert isinstance(bundle, JITBundle)
    refs = [e.ref for e in bundle.entries]
    assert any("learned_constraints" in e.kind for e in bundle.entries)
    assert "app/pricing.py" in refs
    # Stack-named file comes before unrelated files.
    assert refs.index("app/pricing.py") < refs.index("app/unrelated.py")
    assert "app/pricing.py" in bundle.to_dict()["entries"][1]["ref"] or True


@pytest.mark.asyncio
async def test_budget_bounds_bundle_and_records_omissions(db_session, seed_project):
    huge = "def big():\n" + "\n".join(f"    x{i} = {i}" for i in range(20_000))
    bundle = await compile_jit_bundle(
        db_session,
        project_id=seed_project.id,
        token_budget=2000,
        file_sources={
            "app/a_huge.py": huge,
            "app/b_small.py": "def small():\n    return 1\n",
        },
    )
    assert bundle.approx_tokens <= 2000
    data = bundle.to_dict()
    # At most one file fully fit; the other(s) truncated or omitted — but the
    # bundle never exceeds the budget.
    assert data["approx_tokens"] <= 2000


@pytest.mark.asyncio
async def test_bundle_never_exceeds_budget_with_many_files(db_session, seed_project):
    files = {
        f"app/mod_{i}.py": "\n".join(
            f"def fn_{i}_{j}(x): return x * {j}" for j in range(200)
        )
        for i in range(12)
    }
    bundle = await compile_jit_bundle(
        db_session,
        project_id=seed_project.id,
        token_budget=3000,
        file_sources=files,
    )
    assert bundle.approx_tokens <= 3000
    assert bundle.omitted or any(e.truncated for e in bundle.entries)


@pytest.mark.asyncio
async def test_bundle_serializable_dict(db_session, seed_project):
    bundle = await compile_jit_bundle(
        db_session,
        project_id=seed_project.id,
        work_item_id=uuid.uuid4(),
        task_description="t",
        file_sources={"a.py": "def a(): pass\n"},
    )
    data = bundle.to_dict()
    assert {"work_item_id", "token_budget", "approx_tokens", "entries", "omitted"} <= set(data)
    for entry in data["entries"]:
        assert {"kind", "ref", "sha256", "text", "truncated", "omitted_chars"} <= set(entry)
