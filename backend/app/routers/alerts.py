"""Alert CRUD router — POST/GET/DELETE /api/alerts.

Alerts are one-shot: after a push notification fires, the alert's status
changes from 'active' to 'fired' and it is excluded from future polling.

Every operation requires the X-Subscription-Token returned by /api/push/subscribe.
"""

from typing import Annotated

import aiosqlite
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse

from app.db import get_db
from app.models import AlertCreate, AlertIdResponse, AlertResponse
from app.ownership import require_owner

router = APIRouter(prefix="/api/alerts", tags=["alerts"])

Db = Annotated[aiosqlite.Connection, Depends(get_db)]
SubscriptionToken = Annotated[str, Header(alias="X-Subscription-Token")]


def _iso_utc(value: str | None) -> str | None:
    """SQLite stores UTC as 'YYYY-MM-DD HH:MM:SS'; without the Z, JS reads it as local time."""
    return f"{value.replace(' ', 'T')}Z" if value else None


def _row_to_response(row: aiosqlite.Row) -> dict:
    """Convert a DB row to the AlertResponse dict format (camelCase)."""
    return {
        "id": row["id"],
        "lineId": row["line_id"],
        "lineName": row["line_name"],
        "direction": row["direction"],
        "stopId": row["stop_id"],
        "stopName": row["stop_name"],
        "thresholdMinutes": row["threshold_minutes"],
        "subscriptionId": row["subscription_id"],
        "status": row["status"],
        "createdAt": _iso_utc(row["created_at"]),
        "firedAt": _iso_utc(row["fired_at"]),
    }


@router.post("", status_code=201, response_model=AlertIdResponse)
async def create_alert(alert: AlertCreate, db: Db, token: SubscriptionToken) -> JSONResponse:
    """Create a new one-shot alert. Returns 201 with the alert ID."""
    await require_owner(db, alert.subscriptionId, token)

    cursor = await db.execute(
        """
        INSERT INTO alerts
            (line_id, line_name, direction, stop_id, stop_name,
             threshold_minutes, subscription_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            alert.lineId,
            alert.lineName,
            alert.direction,
            alert.stopId,
            alert.stopName,
            alert.thresholdMinutes,
            alert.subscriptionId,
        ),
    )
    alert_id = cursor.lastrowid
    await db.commit()
    await cursor.close()

    return JSONResponse(
        status_code=201,
        content={"id": alert_id, "status": "active"},
    )


@router.get("", response_model=list[AlertResponse])
async def list_alerts(
    subscriptionId: int,
    db: Db,
    token: SubscriptionToken,
    status: str | None = Query(None, description="Filter by status (active/fired/expired)"),
) -> list[dict]:
    """List the alerts of one subscription, optionally filtered by status."""
    await require_owner(db, subscriptionId, token)

    query = "SELECT * FROM alerts WHERE subscription_id = ?"
    params: list = [subscriptionId]
    if status is not None:
        query += " AND status = ?"
        params.append(status)
    query += " ORDER BY created_at DESC"

    cursor = await db.execute(query, params)
    rows = await cursor.fetchall()
    await cursor.close()

    return [_row_to_response(r) for r in rows]


@router.delete("/{alert_id}", status_code=204)
async def delete_alert(
    alert_id: int, subscriptionId: int, db: Db, token: SubscriptionToken
) -> None:
    """Delete one of the subscription's alerts. Returns 204 No Content."""
    await require_owner(db, subscriptionId, token)

    cursor = await db.execute(
        "DELETE FROM alerts WHERE id = ? AND subscription_id = ?", (alert_id, subscriptionId)
    )
    await db.commit()
    if cursor.rowcount == 0:
        await cursor.close()
        raise HTTPException(status_code=404, detail="Alert not found")
    await cursor.close()
