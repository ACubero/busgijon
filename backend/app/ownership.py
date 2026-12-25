"""Prueba de propiedad de una suscripción push.

Los ids son correlativos, así que no bastan para autorizar. El token deriva del
endpoint, que solo conocen el navegador y este servidor, y no exige guardar nada.
"""

import hashlib
import hmac

import aiosqlite
from fastapi import HTTPException

from app.config import settings


def subscription_token(endpoint: str) -> str:
    return hmac.new(settings.vapid_private_key.encode(), endpoint.encode(), hashlib.sha256).hexdigest()


async def require_owner(db: aiosqlite.Connection, subscription_id: int, token: str) -> None:
    """403 tanto si el token no vale como si la suscripción no existe."""
    cursor = await db.execute(
        "SELECT endpoint FROM push_subscriptions WHERE id = ?", (subscription_id,)
    )
    row = await cursor.fetchone()
    await cursor.close()
    if row is None or not hmac.compare_digest(subscription_token(row["endpoint"]).encode(), token.encode()):
        raise HTTPException(status_code=403, detail="Not the owner of this subscription")
