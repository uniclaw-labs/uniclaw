"""Mock helpers for aiohttp-based API clients.

All 16 custom vehicle API clients share the same aiohttp pattern.
These helpers provide reusable fakes so individual client tests
stay focused on logic, not on mocking plumbing.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch


class MockResponse:
    """Configurable fake ``aiohttp.ClientResponse``.

    Usage::

        resp = MockResponse(200, json_data={"ok": True})
        text = await resp.text()          # '{"ok": true}'
        data = await resp.json()          # {"ok": True}
        assert resp.status == 200
    """

    def __init__(
        self,
        status: int = 200,
        json_data: dict | list | None = None,
        text: str | None = None,
        headers: dict | None = None,
        url: str = "https://mock.test/",
    ):
        self.status = status
        self.headers = headers or {}
        self._json_data = json_data
        self._text = text
        self.url = url

    async def text(self) -> str:
        if self._text is not None:
            return self._text
        if self._json_data is not None:
            return json.dumps(self._json_data)
        return ""

    async def json(self, content_type=None) -> dict | list:
        if self._json_data is not None:
            return self._json_data
        if self._text:
            return json.loads(self._text)
        return {}

    async def read(self) -> bytes:
        return (await self.text()).encode()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass


class _SessionMethodProxy:
    """Wraps a list of responses so each call returns the next one."""

    def __init__(self, responses: list[MockResponse]):
        self._responses = list(responses)
        self._index = 0

    def __call__(self, *args, **kwargs):
        resp = self._responses[min(self._index, len(self._responses) - 1)]
        self._index += 1
        return resp  # returns the context-manager-compatible MockResponse


def make_mock_session(
    status: int = 200,
    json_data: dict | list | None = None,
    text: str | None = None,
    headers: dict | None = None,
) -> MagicMock:
    """Return a mock ``aiohttp.ClientSession`` where every HTTP method
    returns the same ``MockResponse``.

    Usage::

        session = make_mock_session(200, {"vehicles": []})
        async with session.get("https://...") as resp:
            data = await resp.json()
    """
    resp = MockResponse(status, json_data, text, headers)
    session = MagicMock(
        spec_set=["get", "post", "put", "delete", "patch", "request", "close", "closed"]
    )
    for method_name in ("get", "post", "put", "delete", "patch", "request"):
        getattr(session, method_name).return_value = resp
    session.close = AsyncMock()
    session.closed = False
    return session


def make_multi_response_session(responses: list[MockResponse]) -> MagicMock:
    """Return a mock session that returns different responses per call.

    Useful for multi-step auth flows (e.g. Ford SSO + Autonomic exchange).
    Responses are consumed in order; the last one repeats if exhausted.

    Usage::

        session = make_multi_response_session([
            MockResponse(200, {"access_token": "tok1"}),
            MockResponse(200, {"access_token": "auto_tok"}),
        ])
    """
    proxy = _SessionMethodProxy(responses)
    session = MagicMock(
        spec_set=["get", "post", "put", "delete", "patch", "request", "close", "closed"]
    )
    for method_name in ("get", "post", "put", "delete", "patch", "request"):
        getattr(session, method_name).side_effect = lambda *a, _p=proxy, **kw: _p(*a, **kw)
    session.close = AsyncMock()
    session.closed = False
    return session


def mock_ssl_fixture():
    """Patch ``_build_ssl_context`` in a provider client module.

    Returns a context manager that can be used as::

        with mock_ssl_fixture():
            client = FordPassClient("user", "pass")
    """
    return patch("ssl.create_default_context", return_value=MagicMock())
