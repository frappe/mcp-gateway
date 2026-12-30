import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable

import httpx

from mcp_gateway.limits import MAX_OAUTH, MAX_RESPONSE, bounded_response

AUTHORIZE_PATH = "/api/method/frappe.integrations.oauth2.authorize"
TOKEN_PATH = "/api/method/frappe.integrations.oauth2.get_token"
REVOKE_PATH = "/api/method/frappe.integrations.oauth2.revoke_token"
MCP_PATH = "/api/v2/mcp"
HOST_PATTERN = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")

Resolver = Callable[[str], Awaitable[list[str]]]


class InvalidSite(Exception):
	pass


def normalize_site(value: str) -> str:
	"""A bare host, from the address a site sent back."""
	value = value.strip().lower().removeprefix("https://").rstrip("/")
	if (
		len(value) > 253
		or not HOST_PATTERN.fullmatch(value)
		or any(len(label) > 63 for label in value.split("."))
	):
		raise InvalidSite
	return value


def typed_host(value: str) -> str:
	"""The host in what a person typed or pasted, such as the link of a page on their site."""
	return re.split(r"[/?#]", re.sub(r"^https?://", "", value.strip(), flags=re.I))[0]


async def resolve_host(host: str) -> list[str]:
	try:
		async with asyncio.timeout(5):
			infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
	except (socket.gaierror, TimeoutError, UnicodeError) as error:
		raise InvalidSite from error
	return [info[4][0] for info in infos]


async def ensure_public(host: str, resolver: Resolver = resolve_host) -> list[str]:
	"""Refuse hosts that resolve to private, loopback, link-local or metadata addresses."""
	addresses = await resolver(host)
	if not addresses or not all(ipaddress.ip_address(address).is_global for address in addresses):
		raise InvalidSite
	return addresses


async def post_to_site(
	http: httpx.AsyncClient, host: str, path: str, resolver: Resolver = resolve_host, **kwargs
) -> httpx.Response:
	"""POST to the address that was checked. A second DNS lookup could answer with a private one."""
	address = (await ensure_public(host, resolver))[0]
	netloc = f"[{address}]" if ":" in address else address
	headers = kwargs.pop("headers", {}) | {"Host": host}
	return await bounded_response(
		http,
		"POST",
		f"https://{netloc}{path}",
		MAX_RESPONSE if path == MCP_PATH else MAX_OAUTH,
		headers=headers,
		extensions={"sni_hostname": host},
		**kwargs,
	)


def outbound_client(timeout: float, transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
	"""One client for every user's calls, so it keeps no cookies: a site could set one for its parent domain.
	Site calls go to an address, and sites on one server share it. A kept connection was verified for the
	first site's name only, so none is kept: each call makes its own TLS handshake for its own site.
	Proxy settings from the environment are ignored."""
	from http.cookiejar import CookieJar, DefaultCookiePolicy

	no_cookies = CookieJar(policy=DefaultCookiePolicy(allowed_domains=[]))
	transport = transport or httpx.AsyncHTTPTransport(
		limits=httpx.Limits(max_connections=32, max_keepalive_connections=0), trust_env=False
	)
	return httpx.AsyncClient(
		timeout=timeout, follow_redirects=False, cookies=no_cookies, transport=transport, trust_env=False
	)


def site_url(host: str, path: str) -> str:
	return f"https://{host}{path}"
