import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from mcp_gateway.limits import bounded_response
from mcp_gateway.tokens import InvalidToken, Sealer

# Where a registered client may send users back to: ChatGPT, OpenAI's app review, Claude, and loopback for Claude Code.
ALLOWED_REDIRECTS = (
	"https://chatgpt.com/connector_platform_oauth_redirect",
	"https://platform.openai.com/apps-manage/oauth",
	"https://claude.ai/api/mcp/auth_callback",
)
ALLOWED_REDIRECT_PREFIXES = ("https://chatgpt.com/connector/oauth/",)
LOOPBACK_HOSTS = ("localhost", "127.0.0.1")
REGISTERED_PREFIX = "dcr."
REGISTERED_TTL = 10 * 365 * 86400
METADATA_CAPACITY = 128
METADATA_TTL = 86400
METADATA_MAX_BYTES = 10_000
METADATA_TIMEOUT = 3


class InvalidClient(Exception):
	pass


@dataclass(frozen=True)
class Client:
	client_id: str
	name: str
	redirect_uris: tuple[str, ...]

	def allows(self, redirect_uri: str) -> bool:
		return any(same_redirect(registered, redirect_uri) for registered in self.redirect_uris)


def is_loopback(uri: str) -> bool:
	parts = urlsplit(uri)
	return parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS


def same_redirect(registered: str, given: str) -> bool:
	"""Exact match, except a loopback redirect may use any port (RFC 8252)."""
	if registered == given:
		return True
	if not (is_loopback(registered) and is_loopback(given)):
		return False
	mine, theirs = urlsplit(registered), urlsplit(given)
	return (mine.hostname, mine.path, mine.query) == (theirs.hostname, theirs.path, theirs.query)


def is_allowed_redirect(uri: str) -> bool:
	if uri in ALLOWED_REDIRECTS or is_loopback(uri):
		return True
	return uri.startswith(ALLOWED_REDIRECT_PREFIXES) and ".." not in uri and "?" not in uri


def register(sealer: Sealer, body: dict) -> dict:
	"""Stateless registration (RFC 7591): the client ID is a sealed copy of the registration."""
	redirect_uris = body.get("redirect_uris")
	if not isinstance(redirect_uris, list) or not redirect_uris:
		raise InvalidClient
	if not all(isinstance(uri, str) and is_allowed_redirect(uri) for uri in redirect_uris):
		raise InvalidClient
	name = str(body.get("client_name") or "AI app")[:100]
	sealed = sealer.seal("client", {"name": name, "redirect_uris": redirect_uris}, REGISTERED_TTL)
	return {
		"client_id": REGISTERED_PREFIX + sealed,
		"client_name": name,
		"redirect_uris": redirect_uris,
		"grant_types": ["authorization_code", "refresh_token"],
		"response_types": ["code"],
		"token_endpoint_auth_method": "none",
	}


class ClientResolver:
	"""Turns a `client_id` into a Client: a sealed registration, or a metadata document URL (CIMD)
	on an allowed host. Documents are kept in memory for a day."""

	def __init__(self, sealer: Sealer, http: httpx.AsyncClient, cimd_hosts, now: Callable = time.time):
		self.sealer = sealer
		self.http = http
		self.cimd_hosts = cimd_hosts
		self.now = now
		self.documents: dict[str, tuple[float, Client]] = {}

	async def resolve(self, client_id: str) -> Client:
		if client_id.startswith(REGISTERED_PREFIX):
			return self.registered(client_id)
		parts = urlsplit(client_id)
		if parts.scheme == "https" and parts.hostname in self.cimd_hosts:
			return await self.metadata_document(client_id)
		raise InvalidClient

	def registered(self, client_id: str) -> Client:
		try:
			claims = self.sealer.open("client", client_id.removeprefix(REGISTERED_PREFIX))
		except InvalidToken as error:
			raise InvalidClient from error
		return Client(client_id, claims["name"], tuple(claims["redirect_uris"]))

	async def metadata_document(self, url: str) -> Client:
		cached = self.documents.get(url)
		if cached and cached[0] > self.now():
			return cached[1]
		client = parse_document(url, await self.fetch(url))
		if len(self.documents) >= METADATA_CAPACITY:
			self.documents.pop(next(iter(self.documents)))
		self.documents[url] = (self.now() + METADATA_TTL, client)
		return client

	async def fetch(self, url: str) -> dict:
		try:
			response = await bounded_response(
				self.http, "GET", url, METADATA_MAX_BYTES, timeout=METADATA_TIMEOUT
			)
		except httpx.HTTPError as error:
			raise InvalidClient from error
		if response.status_code != 200:
			raise InvalidClient
		try:
			return response.json()
		except (ValueError, RecursionError) as error:
			raise InvalidClient from error


def parse_document(url: str, document) -> Client:
	if not isinstance(document, dict):
		raise InvalidClient
	redirect_uris = document.get("redirect_uris")
	if document.get("client_id") != url or not isinstance(redirect_uris, list):
		raise InvalidClient
	name = str(document.get("client_name") or urlsplit(url).hostname)[:100]
	return Client(url, name, tuple(uri for uri in redirect_uris if isinstance(uri, str)))
