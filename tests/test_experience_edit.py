from __future__ import annotations

from datetime import date, timedelta

import pytest
import pytest_asyncio

from krd.models import KRDError
from .fakes import FakeRuntime


def day(offset: int = 0) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


@pytest_asyncio.fixture
async def runtime(tmp_path):
    value = FakeRuntime(tmp_path)
    await value.store.initialize()
    yield value
    await value.close()


@pytest.mark.asyncio
async def test_experience_can_be_updated_and_deleted(runtime):
    created = await runtime.plans.record_experience(
        "persona-a", day(), "原来的梦", kind="dream")
    updated = await runtime.plans.update_experience("persona-a", created["id"], {
        "content": "改过的梦", "kind": "dream", "date": day(1),
    })
    assert updated["content"] == "改过的梦"
    assert updated["date"] == day(1)
    rows = await runtime.plans.experiences("persona-a", day(1))
    assert [row["id"] for row in rows] == [created["id"]]

    await runtime.plans.delete_experience("persona-a", created["id"])
    assert await runtime.plans.experiences("persona-a", day(1)) == []
    with pytest.raises(KRDError):
        await runtime.plans.delete_experience("persona-a", created["id"])


@pytest.mark.asyncio
async def test_experience_update_validates_content(runtime):
    created = await runtime.plans.record_experience("persona-a", day(), "有效的体验")
    with pytest.raises(KRDError):
        await runtime.plans.update_experience("persona-a", created["id"], {"content": "   "})
