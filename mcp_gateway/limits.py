"""Bound work before decoding requests, OAuth documents and site results."""

import asyncio
import time

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse

MAX_REQUEST = 1024 * 1024
MAX_RESPONSE = 4 * 1024 * 1024
MAX_OAUTH = 64 * 1024


class LimitExceeded(httpx.HTTPError):
	pass


class RateLimits:
	"""Per-worker backstop. The edge must also limit traffic before Frappe parses requests."""

	def __init__(self):
		self.counts = {}
		self.minute = 0

	def allowed(self, identity, bucket):
		minute = int(time.monotonic() // 60)
		if minute != self.minute:
			self.counts.clear()
			self.minute = minute
		key = (identity, bucket)
		if len(self.counts) >= 8192 and key not in self.counts:
			return False
		self.counts[key] = self.counts.get(key, 0) + 1
		return self.counts[key] <= (120 if bucket in ("/authorize", "/register") else 1200)


def rate_limited():
	return JSONResponse({"error": "rate_limited"}, 429, headers={"Retry-After": "60"})


class RequestLimits:
	def __init__(self, app):
		self.app = app

	async def __call__(self, scope, receive, send):
		if scope["type"] != "http":
			return await self.app(scope, receive, send)
		request = Request(scope, receive)
		path = scope["path"]
		if path in ("/authorize", "/register", "/token", "/revoke"):
			peer = request.client.host if request.client else ""
			if not request.app.state.rates.allowed(peer, path):
				return await rate_limited()(scope, receive, send)
		if request.method != "POST":
			return await self.app(scope, receive, send)
		await self.post(request, receive, send)

	async def post(self, request, receive, send):
		scope = request.scope
		try:
			async with asyncio.timeout(15):
				body = await read_body(request)
		except TimeoutError:
			return await JSONResponse({"error": "request_timeout"}, 408)(scope, receive, send)
		except LimitExceeded:
			return await JSONResponse({"error": "request_too_large"}, 413)(scope, receive, send)

		await self.app(scope, replay(body, receive), send)


def replay(body, receive):
	pending = True

	async def buffered():
		nonlocal pending
		if pending:
			pending = False
			return {"type": "http.request", "body": body, "more_body": False}
		return await receive()

	return buffered


async def read_body(request):
	limit = MAX_REQUEST if request.scope["path"].endswith("/mcp") else MAX_OAUTH
	body = bytearray()
	async for chunk in request.stream():
		if len(body) + len(chunk) > limit:
			raise LimitExceeded("Request too large")
		body.extend(chunk)
	return bytes(body)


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
