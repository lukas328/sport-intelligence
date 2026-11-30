"""Fast reviewing in Prüfen: a shot whose outcome cannot be seen, «Rest verwerfen», and every
answer kept with how long the question was on the screen (labels, seconds per suggestion)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import asyncpg
import pytest

from handball_api.core.jobs import MemoryJobQueue

from .conftest import Api, setup_club
from .test_auto_events import AUTO
from .test_identity_sync import _finish, _ingest, _tracks
from .test_matches import new_match, upload
from .test_shot_candidates import FOUND

pytestmark = pytest.mark.usefixtures("clean_db")


async def _shots(make_api: Callable[[], Api]) -> tuple[Api, str, list[dict[str, Any]]]:
    api = make_api()
    ids = await setup_club(api)
    m = await new_match(api, ids, opponent_name="HC Kalmoos")
    base = f"/v1/orgs/{ids['org']}/matches/{m['id']}"
    await upload(api, ids, m["id"], b"v" * 100)
    jobs: MemoryJobQueue = api.app.state.jobs
    await _ingest(api, jobs.jobs[-1][2], jobs.jobs[-1][3]["prefix"])
    result = {"tracks": _tracks(), "detector": "model", "events": AUTO}
    await _finish(api, jobs.jobs[-1][2], {**result, "goal_candidates": FOUND})
    rows = (await api.get(f"{base}/shot-candidates")).json()["candidates"]
    return api, base, rows


async def _log(conn: asyncpg.Connection, candidate: str) -> list[tuple[Any, ...]]:
    rows = await conn.fetch(
        "SELECT status, side, outcome, via, shown_ms FROM candidate_reviews "
        "WHERE candidate_id = $1 ORDER BY created_at",
        __import__("uuid").UUID(candidate),
    )
    return [tuple(r) for r in rows]


async def test_a_shot_whose_outcome_cannot_be_seen(
    make_api: Callable[[], Api], owner_conn: asyncpg.Connection
) -> None:
    """«Wurf»: confirmed as a shot of that side, its outcome open; it counts as a shot."""
    api, base, rows = await _shots(make_api)
    c = rows[3]  # nothing in the report
    r = await api.put(
        f"{base}/goal-candidates/{c['id']}/review",
        json={
            "status": "confirmed",
            "side": "own",
            "outcome": "unknown",
            "shown_ms": 2400,
            "via": "key",
        },
    )
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["outcome"]) == ("confirmed", None)
    ev = next(
        e for e in (await api.get(f"{base}/events")).json() if e["id"] == r.json()["event_id"]
    )
    assert (ev["type"], ev["side"], ev["outcome"]) == ("shot", "own", None)
    assert await _log(owner_conn, c["id"]) == [("confirmed", "own", None, "key", 2400)]
    # a goal candidate has no open outcome: it is a goal
    goals = (await api.get(f"{base}/goal-candidates")).json()["candidates"]
    r = await api.put(
        f"{base}/goal-candidates/{goals[0]['id']}/review",
        json={"status": "confirmed", "side": "own", "outcome": "unknown"},
    )
    assert r.status_code == 422


async def test_every_answer_is_kept_with_its_time_on_screen(
    make_api: Callable[[], Api], owner_conn: asyncpg.Connection
) -> None:
    api, base, rows = await _shots(make_api)
    c = rows[3]
    url = f"{base}/goal-candidates/{c['id']}/review"
    await api.put(url, json={"status": "rejected", "shown_ms": 1800, "via": "swipe"})
    await api.put(url, json={"status": None, "via": "key"})  # undo
    await api.put(
        url,
        json={
            "status": "confirmed",
            "side": "opponent",
            "outcome": "save",
            "shown_ms": 3100,
            "via": "tap",
        },
    )
    assert await _log(owner_conn, c["id"]) == [
        ("rejected", None, None, "swipe", 1800),
        ("open", None, None, "key", None),
        ("confirmed", "opponent", "save", "tap", 3100),
    ]
    assert (await api.put(url, json={"status": "rejected", "shown_ms": -1})).status_code == 422


async def test_the_rest_is_rejected_at_once_and_only_what_is_open(
    make_api: Callable[[], Api], owner_conn: asyncpg.Connection
) -> None:
    api, base, rows = await _shots(make_api)
    done, rest = rows[3], [rows[1], rows[4]]
    await api.put(
        f"{base}/goal-candidates/{done['id']}/review",
        json={"status": "confirmed", "side": "own", "outcome": "miss"},
    )
    r = await api.post(
        f"{base}/goal-candidates/reject", json={"ids": [done["id"], *[x["id"] for x in rest]]}
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"rejected": 2}  # the confirmed one stays as it is
    after = {
        x["id"]: x["status"]
        for x in (await api.get(f"{base}/shot-candidates")).json()["candidates"]
    }
    assert after[done["id"]] == "confirmed" and all(after[x["id"]] == "rejected" for x in rest)
    assert await _log(owner_conn, rest[0]["id"]) == [("rejected", None, None, "bulk", None)]
    assert (await api.post(f"{base}/goal-candidates/reject", json={"ids": []})).status_code == 422
