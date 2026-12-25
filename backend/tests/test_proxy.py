"""Tests for the EMTUSA proxy router and client.

Covers:
  - Token single-flight refresh (concurrent requests → only one token call)
  - Endpoint parity (proxy returns same schema as upstream)
  - 502 propagation on upstream 5xx
"""

import asyncio
import time
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.emtusa_client import EmtusaClient, EmtusaError
from app.main import app


def _client_with(handler, token: str | None = "test-token") -> EmtusaClient:
    """EmtusaClient real sobre un transporte simulado (sin red)."""
    client = EmtusaClient()
    client._client = httpx.AsyncClient(
        base_url=settings.emtusa_base_url, transport=httpx.MockTransport(handler)
    )
    if token:
        client._token = token
        client._token_expiry = time.time() + 3600
    return client


@pytest.fixture
def mock_emtusa():
    """Replace the singleton emtusa_client with a mock."""
    # We need to patch the module-level singleton used by the proxy router
    with patch("app.routers.proxy.emtusa_client") as mock:
        mock.get = AsyncMock(return_value={"paradas": [{"idparada": 1}]})
        yield mock


@pytest.mark.asyncio
async def test_proxy_returns_200_on_success(mock_emtusa):
    """Proxy forwards and returns JSON from EMTUSA."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/emtusa/paradas/todasParadas")

    assert resp.status_code == 200
    assert resp.json() == {"paradas": [{"idparada": 1}]}
    mock_emtusa.get.assert_called_once_with("paradas/todasParadas")


@pytest.mark.asyncio
async def test_proxy_returns_502_on_emtusa_5xx(mock_emtusa):
    """Proxy returns 502 when EMTUSA upstream returns 5xx."""
    mock_emtusa.get = AsyncMock(side_effect=EmtusaError(502, "Upstream down"))

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/emtusa/paradas/parada/46")

    assert resp.status_code == 502
    assert "error" in resp.json()


@pytest.mark.asyncio
async def test_proxy_returns_401_on_token_refresh_failure(mock_emtusa):
    """Proxy returns 401 when token refresh fails after retry."""
    mock_emtusa.get = AsyncMock(side_effect=EmtusaError(401, "Token refresh failed"))

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/emtusa/paradas/todasParadas")

    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_health_endpoint():
    """Health check returns 200 with ok status."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health")

    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_token_single_flight_refresh():
    """Two concurrent requests with no cached token → only one token request.

    This tests the asyncio.Lock single-flight pattern in EmtusaClient.
    """
    client = EmtusaClient()

    # Mock the httpx client to count token requests
    token_call_count = 0
    token_response = {"access_token": "test-token", "expires_in": 3600}

    class MockResponse:
        def __init__(self, status_code, json_data=None):
            self.status_code = status_code
            self._json = json_data or {}

        def json(self):
            return self._json

        def raise_for_status(self):
            if self.status_code >= 400:
                raise Exception(f"HTTP {self.status_code}")

    class MockHttpClient:
        is_closed = False

        async def post(self, url, params=None, headers=None):
            nonlocal token_call_count
            token_call_count += 1
            # Simulate small delay to encourage race condition
            await asyncio.sleep(0.05)
            return MockResponse(200, token_response)

        async def get(self, url, headers=None):
            return MockResponse(200, {"data": "ok"})

        async def aclose(self):
            pass

    client._client = MockHttpClient()

    # Launch two concurrent _ensure_token calls
    results = await asyncio.gather(
        client._ensure_token(),
        client._ensure_token(),
    )

    assert results[0] == "test-token"
    assert results[1] == "test-token"
    # Only one token request should have been made despite concurrency
    assert token_call_count == 1, f"Expected 1 token call, got {token_call_count}"


@pytest.mark.parametrize("endpoint", [
    "https://evil.test/x",
    "http://127.0.0.1/admin",
    "//evil.test/x",
    "paradas/../login",
    "login",
    "paradas",
    "paradas/parada/1?x=https://evil.test",
    "",
])
async def test_client_rejects_endpoints_outside_emtusa(endpoint):
    """Nunca se envía el token fuera de los recursos permitidos de EMTUSA."""
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={})

    with pytest.raises(EmtusaError) as exc:
        await _client_with(handler).get(endpoint)
    assert exc.value.status == 400
    assert requests == []


@pytest.mark.parametrize("endpoint", [
    "paradas/todasParadas",
    "paradas/parada/46",
    "paradas/lineasParada/46",
    "lineas/lineas",
    "trayectos/trayectos/1/2",
    "autobuses/coordenadas",
])
async def test_client_allows_endpoints_used_by_the_app(endpoint):
    client = _client_with(lambda request: httpx.Response(200, json={"path": request.url.path}))
    assert await client.get(endpoint) == {"path": f"/emtusasiri/{endpoint}"}


def _fail_with(status):
    return lambda request: httpx.Response(status, json={})


def _network_down(request):
    raise httpx.ConnectError("boom", request=request)


def _login_without_token(request):
    return httpx.Response(200, json={"error": "x"})


@pytest.mark.parametrize("handler", [
    _fail_with(400), _fail_with(401), _fail_with(403), _fail_with(500),
    _network_down, _login_without_token,
])
async def test_login_errors_never_expose_credentials(handler, monkeypatch, caplog):
    """La respuesta y los logs no contienen usuario ni contraseña si falla el login."""
    monkeypatch.setattr(settings, "emtusa_auth_user", "usuario-secreto")
    monkeypatch.setattr(settings, "emtusa_auth_pass", "clave-secreta")
    caplog.set_level("INFO")

    with patch("app.routers.proxy.emtusa_client", _client_with(handler, token=None)):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/api/emtusa/paradas/parada/46")

    assert resp.status_code in (401, 502)
    for secret in ("usuario-secreto", "clave-secreta"):
        assert secret not in resp.text
        assert secret not in caplog.text


async def test_unexpected_error_is_generic(mock_emtusa):
    mock_emtusa.get = AsyncMock(side_effect=RuntimeError("detalle interno"))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/emtusa/paradas/parada/46")
    assert resp.status_code == 502
    assert "detalle interno" not in resp.text


@pytest.mark.parametrize("handler,expected", [
    (_fail_with(404), 404),
    (_fail_with(400), 400),
    (_fail_with(503), 502),
    (_network_down, 502),
])
async def test_upstream_status_is_preserved_for_4xx(handler, expected):
    """Un 404 de EMTUSA no es una caída del proxy: el frontend los trata distinto."""
    with patch("app.routers.proxy.emtusa_client", _client_with(handler)):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/api/emtusa/paradas/parada/99999")
    assert resp.status_code == expected


async def test_concurrent_401_refresh_token_once():
    """Varias peticiones con el mismo token caducado provocan un único login."""
    logins = 0

    async def handler(request):
        nonlocal logins
        if request.url.path.endswith("/login"):
            logins += 1
            return httpx.Response(200, json={"access_token": f"nuevo-{logins}", "expires_in": 3600})
        # Respuestas escalonadas: las últimas llegan con el token ya renovado
        await asyncio.sleep(0.01 * int(request.url.path.rsplit("/", 1)[1]))
        ok = request.headers["authorization"] != "Bearer caducado"
        return httpx.Response(200 if ok else 401, json={"ok": ok})

    client = _client_with(handler, token="caducado")
    results = await asyncio.gather(*(client.get(f"paradas/parada/{i}") for i in range(6)))
    assert all(r == {"ok": True} for r in results)
    assert logins == 1
