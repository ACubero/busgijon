"""Tests for the background poller matching logic.

Covers:
  - Fires when arrival ≤ threshold minutes
  - Skips when arrival > threshold minutes
  - Only polls stops with active alerts (poll efficiency)
  - Marks alert as fired after notification
  - extract_arrivals parses EMTUSA stop-detail correctly
  - find_matching matches on line + direction
"""

import asyncio
import json
import time
from unittest.mock import AsyncMock, Mock, patch

import pytest
from pywebpush import WebPushException

from app.emtusa_client import EmtusaError
from app.poller import (
    PushResult,
    build_payload,
    extract_arrivals,
    find_matching,
    get_active_alerts,
    mark_fired,
    poll_once,
    send_push,
)
from tests.conftest import insert_alert, insert_subscription


def test_extract_arrivals_basic():
    """extract_arrivals parses EMTUSA stop-detail format correctly."""
    stop_data = {
        "idparada": 46,
        "descripcion": "Uria 33",
        "llegadas": [
            {
                "minutos": 3,
                "linea": {"codigo": "1", "descripcion": "Línea 1"},
                "trayecto": {"destino": "Centro"},
            },
            {
                "minutos": 8,
                "linea": {"codigo": "2", "descripcion": "Línea 2"},
                "trayecto": {"destino": "Hospital"},
            },
        ],
    }

    arrivals = extract_arrivals(stop_data)
    assert len(arrivals) == 2
    assert arrivals[0]["lineId"] == "1"
    assert arrivals[0]["direction"] == "Centro"
    assert arrivals[0]["minutes"] == 3
    assert arrivals[0]["stopId"] == "46"
    assert arrivals[0]["stopName"] == "Uria 33"


def test_extract_arrivals_empty():
    """extract_arrivals handles no llegadas gracefully."""
    stop_data = {"idparada": 46, "descripcion": "Uria 33", "llegadas": []}
    arrivals = extract_arrivals(stop_data)
    assert arrivals == []


def test_find_matching_found():
    """find_matching returns the arrival matching line + direction."""
    arrivals = [
        {"lineId": "1", "direction": "Centro", "minutes": 3},
        {"lineId": "2", "direction": "Hospital", "minutes": 8},
    ]
    alert = {"line_id": "2", "direction": "Hospital"}

    result = find_matching(arrivals, alert)
    assert result is not None
    assert result["lineId"] == "2"
    assert result["minutes"] == 8


def test_find_matching_not_found():
    """find_matching returns None when no arrival matches."""
    arrivals = [
        {"lineId": "1", "direction": "Centro", "minutes": 3},
    ]
    alert = {"line_id": "99", "direction": "NoMatch"}

    result = find_matching(arrivals, alert)
    assert result is None


def test_find_matching_line_matches_but_direction_differs():
    """find_matching does not match if direction differs."""
    arrivals = [
        {"lineId": "1", "direction": "Centro", "minutes": 3},
    ]
    alert = {"line_id": "1", "direction": "Hospital"}

    result = find_matching(arrivals, alert)
    assert result is None


def test_build_payload_format():
    """build_payload produces the expected notification format."""
    alert = {
        "id": 7,
        "line_id": "1",
        "direction": "Centro",
        "stop_name": "Uria 33",
        "stop_id": "46",
    }
    arrival = {"minutes": 3, "lineId": "1", "direction": "Centro"}

    payload = build_payload(alert, arrival)

    assert payload["title"] == "L1 - Centro"
    assert "Llegada en 3 min" in payload["body"]
    assert "Uria 33" in payload["body"]
    assert payload["data"]["stopId"] == "46"
    assert payload["data"]["lineId"] == "1"
    assert payload["data"]["url"] == "/apps/busgijon/"
    assert payload["tag"] == "busgijon-alert-7"


def test_build_payload_cleans_corrupt_text_and_missing_stop_name():
    alert = {"id": 1, "line_id": "1", "direction": "MONTEA❤A", "stop_name": None, "stop_id": "46"}
    payload = build_payload(alert, {"minutes": 0})
    assert payload["title"] == "L1 - MONTEAA"
    assert payload["body"] == "Bus en la parada (#46)"


def test_build_payload_keeps_spanish_characters():
    alert = {"id": 1, "line_id": "1", "direction": "PEÑA ÁÉÍÓÚ ü", "stop_name": "Cañón", "stop_id": "46"}
    payload = build_payload(alert, {"minutes": 2})
    assert payload["title"] == "L1 - PEÑA ÁÉÍÓÚ ü"
    assert "Cañón" in payload["body"]


@pytest.mark.asyncio
async def test_get_active_alerts_only_returns_active(test_db, db_connection):
    """get_active_alerts returns only alerts with status='active'."""
    sub_id = await insert_subscription(db_connection)
    await insert_alert(db_connection, sub_id, status="active")
    await insert_alert(db_connection, sub_id, status="fired")

    alerts = await get_active_alerts(test_db)
    assert len(alerts) == 1
    assert alerts[0]["status"] == "active"


@pytest.mark.asyncio
async def test_get_active_alerts_empty(test_db):
    """get_active_alerts returns empty list when no active alerts."""
    alerts = await get_active_alerts(test_db)
    assert alerts == []


@pytest.mark.asyncio
async def test_mark_fired_changes_status(test_db, db_connection):
    """mark_fired sets status to 'fired' and records fired_at."""
    sub_id = await insert_subscription(db_connection)
    alert_id = await insert_alert(db_connection, sub_id, status="active")

    await mark_fired(test_db, alert_id)

    cursor = await db_connection.execute(
        "SELECT status, fired_at FROM alerts WHERE id = ?", (alert_id,)
    )
    row = await cursor.fetchone()
    await cursor.close()
    assert row["status"] == "fired"
    assert row["fired_at"] is not None


def _arrival(minutes, line="1", destination="Centro") -> dict:
    return {
        "minutos": minutes,
        "linea": {"codigo": line, "descripcion": f"Línea {line}"},
        "trayecto": {"destino": destination},
    }


def _stop(*arrivals, stop_id="46") -> dict:
    return {"idparada": stop_id, "descripcion": "Uria 33", "llegadas": list(arrivals)}


@pytest.fixture
def poller_env():
    """Sustituye EMTUSA y el envío push; el ciclo del poller es el real."""
    with patch("app.poller.send_push", return_value=PushResult.SENT) as push, \
         patch("app.poller.emtusa_client") as client:
        client.get = AsyncMock(return_value=_stop(_arrival(3)))
        yield client.get, push


async def _status(db, alert_id: int) -> str:
    cursor = await db.execute("SELECT status FROM alerts WHERE id = ?", (alert_id,))
    row = await cursor.fetchone()
    await cursor.close()
    return row["status"]


async def test_poll_queries_each_stop_once(test_db, db_connection, poller_env):
    """3 alertas en 2 paradas → 2 peticiones a EMTUSA."""
    get, _ = poller_env
    sub_id = await insert_subscription(db_connection)
    await insert_alert(db_connection, sub_id, stop_id="46", line_id="1")
    await insert_alert(db_connection, sub_id, stop_id="46", line_id="2")
    await insert_alert(db_connection, sub_id, stop_id="49", line_id="3")

    await poll_once(test_db)

    assert sorted(c.args[0] for c in get.await_args_list) == ["paradas/parada/46", "paradas/parada/49"]


async def test_poll_does_nothing_without_alerts(test_db, poller_env):
    get, push = poller_env
    await poll_once(test_db)
    get.assert_not_awaited()
    push.assert_not_called()


@pytest.mark.parametrize("minutes,status", [(0, "fired"), (5, "fired"), (6, "active"), (None, "active")])
async def test_poll_fires_only_within_threshold(test_db, db_connection, poller_env, minutes, status):
    get, push = poller_env
    get.return_value = _stop(_arrival(minutes))
    sub_id = await insert_subscription(db_connection)
    alert_id = await insert_alert(db_connection, sub_id, threshold_minutes=5)

    await poll_once(test_db)

    assert await _status(db_connection, alert_id) == status
    assert push.call_count == (1 if status == "fired" else 0)


@pytest.mark.parametrize("age_min,status", [(59, "fired"), (61, "expired")])
async def test_alert_expires_after_an_hour(test_db, db_connection, poller_env, age_min, status):
    get, push = poller_env
    sub_id = await insert_subscription(db_connection)
    alert_id = await insert_alert(db_connection, sub_id)
    await db_connection.execute(
        "UPDATE alerts SET created_at = datetime('now', ?)", (f"-{age_min} minutes",)
    )
    await db_connection.commit()

    await poll_once(test_db)

    assert await _status(db_connection, alert_id) == status
    assert push.call_count == get.await_count == (1 if status == "fired" else 0)


async def test_expiry_does_not_touch_fired_alerts(test_db, db_connection, poller_env):
    sub_id = await insert_subscription(db_connection)
    alert_id = await insert_alert(db_connection, sub_id, status="fired")
    await db_connection.execute("UPDATE alerts SET created_at = datetime('now', '-2 days')")
    await db_connection.commit()

    await poll_once(test_db)

    assert await _status(db_connection, alert_id) == "fired"


async def test_fired_alert_is_not_sent_again(test_db, db_connection, poller_env):
    _, push = poller_env
    sub_id = await insert_subscription(db_connection)
    await insert_alert(db_connection, sub_id)
    await poll_once(test_db)
    await poll_once(test_db)
    assert push.call_count == 1


async def test_push_failure_keeps_alert_active(test_db, db_connection, poller_env):
    _, push = poller_env
    push.return_value = PushResult.FAILED
    sub_id = await insert_subscription(db_connection)
    alert_id = await insert_alert(db_connection, sub_id)
    await poll_once(test_db)
    assert await _status(db_connection, alert_id) == "active"


async def test_fetch_error_in_one_stop_does_not_block_others(test_db, db_connection, poller_env):
    get, _ = poller_env
    get.side_effect = [EmtusaError(502, "x"), _stop(_arrival(3), stop_id="49")]
    sub_id = await insert_subscription(db_connection)
    first = await insert_alert(db_connection, sub_id, stop_id="46")
    second = await insert_alert(db_connection, sub_id, stop_id="49")
    await poll_once(test_db)
    assert await _status(db_connection, first) == "active"
    assert await _status(db_connection, second) == "fired"


@pytest.mark.parametrize("bad", [
    {"idparada": "46", "llegadas": None},
    {"idparada": "46", "llegadas": [{"minutos": 3, "linea": None, "trayecto": None}]},
    {"idparada": "46", "llegadas": ["basura"]},
])
async def test_malformed_stop_does_not_block_others(test_db, db_connection, poller_env, bad):
    get, _ = poller_env
    get.side_effect = [bad, _stop(_arrival(3), stop_id="49")]
    sub_id = await insert_subscription(db_connection)
    await insert_alert(db_connection, sub_id, stop_id="46")
    second = await insert_alert(db_connection, sub_id, stop_id="49")
    await poll_once(test_db)
    assert await _status(db_connection, second) == "fired"


async def test_poll_uses_the_soonest_bus(test_db, db_connection, poller_env):
    """El orden de la API no importa: avisa por el bus más próximo."""
    get, push = poller_env
    get.return_value = _stop(_arrival(None), _arrival(18), _arrival(4))
    sub_id = await insert_subscription(db_connection)
    alert_id = await insert_alert(db_connection, sub_id, threshold_minutes=5)
    await poll_once(test_db)
    assert await _status(db_connection, alert_id) == "fired"
    assert "4 min" in push.call_args.args[1]["body"]


SUB_JSON = json.dumps({"endpoint": "https://fcm.test/x", "keys": {"auth": "a", "p256dh": "b"}})


@pytest.mark.parametrize("error,expected", [
    (None, PushResult.SENT),
    (WebPushException("gone", response=Mock(status_code=410, text="")), PushResult.GONE),
    (WebPushException("not found", response=Mock(status_code=404, text="")), PushResult.GONE),
    (WebPushException("server", response=Mock(status_code=500, text="")), PushResult.FAILED),
    (WebPushException("sin respuesta"), PushResult.FAILED),
    (TimeoutError(), PushResult.FAILED),
])
def test_send_push_result(error, expected):
    with patch("app.poller.webpush", side_effect=error) as webpush:
        assert send_push(SUB_JSON, {"title": "x"}, ttl=180) is expected
    assert webpush.call_args.kwargs["timeout"] > 0
    assert webpush.call_args.kwargs["ttl"] == 180


async def test_gone_subscription_expires_its_alerts(test_db, db_connection, poller_env):
    get, push = poller_env
    get.return_value = _stop(_arrival(3), _arrival(4, line="2"))
    gone = await insert_subscription(db_connection, endpoint="https://fcm.test/gone")
    other = await insert_subscription(db_connection, endpoint="https://fcm.test/other")
    a1 = await insert_alert(db_connection, gone, line_id="1")
    a2 = await insert_alert(db_connection, gone, line_id="2")
    a3 = await insert_alert(db_connection, other, line_id="1")
    push.side_effect = lambda sub, *_: PushResult.GONE if "gone" in sub else PushResult.SENT

    await poll_once(test_db)

    assert [await _status(db_connection, a) for a in (a1, a2, a3)] == ["expired", "expired", "fired"]
    assert push.call_count == 2


async def test_slow_push_does_not_block_the_event_loop(test_db, db_connection, poller_env):
    _, push = poller_env

    def slow(*_):
        time.sleep(0.3)
        return PushResult.SENT

    push.side_effect = slow
    sub_id = await insert_subscription(db_connection)
    await insert_alert(db_connection, sub_id)

    task = asyncio.create_task(poll_once(test_db))
    ticks = 0
    while not task.done():
        await asyncio.sleep(0.01)
        ticks += 1
    assert ticks > 5


async def test_push_ttl_covers_the_wait(test_db, db_connection, poller_env):
    get, push = poller_env
    get.return_value = _stop(_arrival(4))
    sub_id = await insert_subscription(db_connection)
    await insert_alert(db_connection, sub_id, threshold_minutes=5)
    await poll_once(test_db)
    assert push.call_args.args[2] == 240
