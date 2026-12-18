import asyncio

import httpx
import pytest

from mcp_gateway.limits import LimitExceeded, bounded_response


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
