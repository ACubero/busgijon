"""Background asyncio poller for bus alerts.

Runs a loop every ~30 seconds (configurable via POLL_INTERVAL_SECONDS):
  1. Expire the active alerts older than ALERT_LIFETIME_MIN.
  2. Fetch all active alerts from SQLite.
  3. If no active alerts, skip the cycle entirely (poll efficiency).
  4. Group alerts by unique stop_id and fetch EMTUSA stop detail for each.
  5. For each alert, check if a matching line/direction bus is within
     the threshold minutes. If so, send a Web Push notification and
     mark the alert as 'fired' (one-shot).
"""

import asyncio
import json
import logging
import re
from enum import Enum

import aiosqlite
from pywebpush import WebPushException, webpush

from app.config import settings
from app.emtusa_client import emtusa_client

logger = logging.getLogger("busgijon.poller")

# ── Poller state ────────────────────────────────────────────────────────

_poller_running = False

ALERT_LIFETIME_MIN = 60
PUSH_TIMEOUT_S = 10
PUSH_MIN_TTL_S = 60


# ── Helpers ─────────────────────────────────────────────────────────────


def extract_arrivals(stop_data: dict) -> list[dict]:
    """Extract arrival info from an EMTUSA stop-detail response.

    Mirrors the frontend's extractArrivals() in main.js, returning a list
    of dicts with: lineId, lineName, direction, stopId, stopName, minutes.
    """
    arrivals = []
    # La API envía null en campos vacíos, y .get(clave, defecto) no lo cubre
    llegadas = stop_data.get("llegadas") or []
    stop_name = stop_data.get("descripcion") or ""
    stop_id = stop_data.get("idparada") or ""

    for item in llegadas:
        linea = item.get("linea") or {}
        trayecto = item.get("trayecto") or {}

        arrivals.append({
            "lineId": str(linea.get("codigo", "") or linea.get("idlinea", "")),
            "lineName": linea.get("descripcion", ""),
            "direction": trayecto.get("destino", "") or trayecto.get("descripcion", ""),
            "stopId": str(stop_id),
            "stopName": stop_name,
            "minutes": item.get("minutos"),
        })

    return arrivals


def find_matching(arrivals: list[dict], alert: dict) -> dict | None:
    """Find the soonest arrival that matches the alert's line + direction.

    Returns the matching arrival dict, or None if no match.
    """
    matches = [
        a for a in arrivals
        if a["lineId"] == str(alert["line_id"]) and a["direction"] == alert["direction"]
    ]
    return min(
        matches,
        key=lambda a: a["minutes"] if a["minutes"] is not None else float("inf"),
        default=None,
    )


async def get_active_alerts(db_path: str) -> list[dict]:
    """Fetch all active (unfired) alerts from the database."""
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT a.*, s.subscription_json
            FROM alerts a
            JOIN push_subscriptions s ON a.subscription_id = s.id
            WHERE a.status = 'active'
            """
        )
        rows = await cursor.fetchall()
        await cursor.close()
        return [dict(r) for r in rows]


async def mark_fired(db_path: str, alert_id: int) -> None:
    """Mark an alert as fired (one-shot) in the database."""
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            "UPDATE alerts SET status = 'fired', fired_at = datetime('now') WHERE id = ?",
            (alert_id,),
        )
        await db.commit()


async def expire_subscription_alerts(db_path: str, subscription_id: int) -> None:
    """Expire the active alerts of a subscription the browser has discarded."""
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            "UPDATE alerts SET status = 'expired' WHERE subscription_id = ? AND status = 'active'",
            (subscription_id,),
        )
        await db.commit()


async def expire_old_alerts(db_path: str) -> int:
    """Expire the alerts whose bus never came within the threshold. Returns how many."""
    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute(
            "UPDATE alerts SET status = 'expired' "
            "WHERE status = 'active' AND created_at <= datetime('now', ?)",
            (f"-{ALERT_LIFETIME_MIN} minutes",),
        )
        await db.commit()
        return cursor.rowcount


class PushResult(Enum):
    SENT = "sent"
    FAILED = "failed"
    GONE = "gone"  # the subscription no longer exists: retrying is pointless


def send_push(subscription_json: str, payload: dict, ttl: int = PUSH_MIN_TTL_S) -> PushResult:
    """Send a Web Push notification via pywebpush (blocking: run it in a thread).

    `ttl` is how long the push service keeps the message if the phone is asleep;
    pywebpush defaults to 0, which drops it. Errors are logged, never raised.
    """
    try:
        webpush(
            subscription_info=json.loads(subscription_json),
            data=json.dumps(payload),
            vapid_private_key=settings.vapid_private_key,
            vapid_claims={"sub": settings.vapid_subject},
            timeout=PUSH_TIMEOUT_S,
            ttl=ttl,
            headers={"Urgency": "high"},
        )
        return PushResult.SENT
    except WebPushException as e:
        logger.error("WebPush failed: %s", e)
        gone = e.response is not None and e.response.status_code in (404, 410)
        return PushResult.GONE if gone else PushResult.FAILED
    except Exception as e:
        logger.error("Push send error: %s", e)
        return PushResult.FAILED


def fix_text(text: str | None) -> str:
    """Strip characters corrupted in EMTUSA's database (same rule as fixText in ui.js)."""
    return re.sub(r"[^\x20-\x7E\u00A0-\u024F]", "", text or "").strip()


def build_payload(alert: dict, arrival: dict) -> dict:
    """Build the Web Push notification payload.

    Format per design spec:
    {
        "title": "L1 - Centro",
        "body": "Llegada en 3 min a parada Uria 33 (#46)",
        "tag": "busgijon-alert-7",
        "data": { "url": "/apps/busgijon/", "stopId": "46", "lineId": "1" }
    }
    """
    minutes = arrival.get("minutes", "?")
    line_id = alert["line_id"]
    direction = fix_text(alert["direction"])
    stop_name = fix_text(alert.get("stop_name"))
    stop_id = alert["stop_id"]
    when = "Bus en la parada" if minutes == 0 else f"Llegada en {minutes} min a parada"

    return {
        "title": f"L{line_id} - {direction}",
        "body": " ".join(filter(None, [when, stop_name, f"(#{stop_id})"])),
        # Sin un tag propio, cada aviso reemplaza al anterior en el móvil
        "tag": f"busgijon-alert-{alert['id']}",
        "data": {
            "url": "/apps/busgijon/",
            "stopId": str(stop_id),
            "lineId": str(line_id),
        },
    }


# ── Main poller loop ────────────────────────────────────────────────────


async def process_stop(db_path: str, stop_id: str, stop_alerts: list[dict]) -> None:
    """Fetch one stop and fire the alerts whose bus is within the threshold."""
    try:
        stop_detail = await emtusa_client.get(f"paradas/parada/{stop_id}")
    except Exception as e:
        logger.warning("Fetch error for stop %s: %s", stop_id, e)
        return

    if not isinstance(stop_detail, dict):
        logger.warning("Unexpected response type for stop %s", stop_id)
        return

    arrivals = extract_arrivals(stop_detail)
    gone: set[int] = set()

    for alert in stop_alerts:
        if alert["subscription_id"] in gone:
            continue

        matching = find_matching(arrivals, alert)
        if matching is None:
            continue

        minutes = matching.get("minutes")
        if minutes is None or minutes > alert["threshold_minutes"]:
            continue

        payload = build_payload(alert, matching)
        ttl = max(int(minutes) * 60, PUSH_MIN_TTL_S)
        result = await asyncio.to_thread(send_push, alert["subscription_json"], payload, ttl)

        if result is PushResult.SENT:
            await mark_fired(db_path, alert["id"])
            logger.info(
                "Alert %d fired: L%s %s @ %d min (stop %s)",
                alert["id"], alert["line_id"], alert["direction"], minutes, stop_id,
            )
        elif result is PushResult.GONE:
            gone.add(alert["subscription_id"])
            await expire_subscription_alerts(db_path, alert["subscription_id"])
            logger.info("Subscription %d is gone: alerts expired", alert["subscription_id"])
        else:
            logger.warning("Alert %d: push failed, will retry next cycle", alert["id"])


async def poll_once(db_path: str) -> None:
    """Run a single polling cycle, querying each stop with active alerts once."""
    if expired := await expire_old_alerts(db_path):
        logger.info("%d alerts expired after %d min", expired, ALERT_LIFETIME_MIN)

    active_alerts = await get_active_alerts(db_path)
    if not active_alerts:
        return

    unique_stops: dict[str, list[dict]] = {}
    for alert in active_alerts:
        unique_stops.setdefault(alert["stop_id"], []).append(alert)

    logger.info("Polling %d stops for %d active alerts", len(unique_stops), len(active_alerts))

    for stop_id, stop_alerts in unique_stops.items():
        try:
            await process_stop(db_path, stop_id, stop_alerts)
        except Exception:
            logger.exception("Error processing stop %s", stop_id)


async def poller_loop(interval: int = 30) -> None:
    """Main polling loop. Runs until _poller_running is set to False."""
    global _poller_running
    _poller_running = True

    logger.info("Poller started (interval=%ds)", interval)

    while _poller_running:
        try:
            await asyncio.sleep(interval)
            if not _poller_running:
                break
            await poll_once(settings.db_path)
        except asyncio.CancelledError:
            logger.info("Poller cancelled")
            break
        except Exception:
            logger.exception("Poller cycle error")

    logger.info("Poller stopped")


async def start_poller(app=None) -> asyncio.Task:
    """Start the background poller task. Returns the asyncio Task."""
    interval = settings.poll_interval_seconds
    task = asyncio.create_task(poller_loop(interval))
    return task


async def stop_poller(task: asyncio.Task) -> None:
    """Stop the background poller task gracefully."""
    global _poller_running
    _poller_running = False
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
