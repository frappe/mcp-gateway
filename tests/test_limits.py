import asyncio

import httpx
import pytest
from test_mcp import FakeSiteMcp, call, make_client, ok

from mcp_gateway.limits import (
	MAX_OAUTH,
	MAX_REQUEST,
	MAX_RESPONSE,
	LimitExceeded,
	RateLimits,
	bounded_response,
)


@pytest.mark.parametrize(
	"path,limit", [("/register", MAX_OAUTH), ("/token", MAX_OAUTH), ("/crm/mcp", MAX_REQUEST)]
)
def test_incoming_body_is_bounded(path, limit):
	client = make_client(FakeSiteMcp())
	assert client.post(path, content=b"x" * (limit + 1)).status_code == 413


def test_limited_response_stops_reading_chunks():
	async def stream():
		yield b"abcd"
		yield b"efgh"
		pytest.fail("read past limit")

	async def check():
		transport = httpx.MockTransport(lambda request: httpx.Response(200, content=stream()))
		async with httpx.AsyncClient(transport=transport) as client:
			with pytest.raises(LimitExceeded):
				await bounded_response(client, "GET", "https://example.test", 6)

	asyncio.run(check())


def test_two_grants_behind_one_peer_have_separate_budgets(monkeypatch):
	limits = RateLimits()
	monkeypatch.setattr("mcp_gateway.limits.time.monotonic", lambda: 60)
	assert all(limits.allowed("first", "mcp") for _ in range(1200))
	assert not limits.allowed("first", "mcp")
	assert limits.allowed("second", "mcp")
	monkeypatch.setattr("mcp_gateway.limits.time.monotonic", lambda: 120)
	assert limits.allowed("first", "mcp")


@pytest.mark.parametrize("value", [b"NaN", b"1e999", b"[" * 40 + b"0" + b"]" * 40])
def test_invalid_or_deep_json_is_rejected(value):
	site = FakeSiteMcp()
	body = b'{"jsonrpc":"2.0","id":1,"method":"ping","params":{"value":' + value + b"}}"
	response = make_client(site).post("/crm/mcp", content=body)
	assert response.status_code == 400
	assert not site.calls


@pytest.mark.parametrize(
	"response",
	[
		httpx.Response(200, content=b"x" * (MAX_RESPONSE + 1)),
		httpx.Response(200, json=ok({"rows": ["x" * 4000] * 550})),
		httpx.Response(200, json={"result": {"content": []}}),
		httpx.Response(500, json=ok({"saved": True})),
	],
)
def test_unconfirmed_or_unbounded_results_are_errors(response):
	site = FakeSiteMcp()
	site.reply = lambda body: response
	result = call(make_client(site), "list_records", {"doctype": "CRM Deal"})
	assert result["isError"]


def test_large_timeline_is_returned_without_silent_row_loss():
	site = FakeSiteMcp()
	rows = ["x" * 4000] * 40
	site.reply = lambda body: httpx.Response(200, json=ok({"rows": rows}))
	result = call(make_client(site), "get_activities", {"name": "DEAL-1"})
	assert result["structuredContent"]["rows"] == rows


def test_site_error_returns_guidance_without_sensitive_details():
	site = FakeSiteMcp()
	error = {
		"error": {"message": "Mandatory fields missing for secret@example.com"},
		"jsonrpc": "2.0",
		"id": 1,
	}
	site.reply = lambda body: httpx.Response(200, json=error)
	result = call(make_client(site), "list_records", {"doctype": "CRM Deal"})
	assert "get_record_fields" in result["content"][0]["text"]
	assert "secret" not in str(result)
