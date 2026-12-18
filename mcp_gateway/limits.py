"""Bound work before decoding requests, OAuth documents and site results."""

import asyncio

import httpx

MAX_REQUEST = 256 * 1024
MAX_RESPONSE = 4 * 1024 * 1024
MAX_OAUTH = 64 * 1024


class LimitExceeded(httpx.HTTPError):
	pass


async def bounded_response(http, method, url, limit, **kwargs):
	"""Request identity encoding to bound memory even before decompression."""
	headers = kwargs.pop("headers", {}) | {"Accept-Encoding": "identity"}
	try:
		async with asyncio.timeout(kwargs.get("timeout", 8)):
			async with http.stream(
				method, url, headers=headers, follow_redirects=False, **kwargs
			) as response:
				if response.headers.get("content-encoding", "identity").lower() != "identity":
					raise LimitExceeded("Unexpected response encoding")
				data = bytearray()
				async for chunk in response.aiter_bytes():
					if len(data) + len(chunk) > limit:
						raise LimitExceeded("Response too large")
					data.extend(chunk)
				return httpx.Response(response.status_code, content=bytes(data))
	except TimeoutError as error:
		raise httpx.TimeoutException("Upstream deadline exceeded") from error
