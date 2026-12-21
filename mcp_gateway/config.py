import base64
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit

KEY_BYTES = 32
MIN_SECRET_LENGTH = 32


@dataclass(frozen=True)
class Settings:
	issuer: str
	keys: dict[str, bytes]
	current_key: str
	openai_challenge: str | None = None
	docs_url: str | None = None
	privacy_url: str | None = None
	terms_url: str | None = None
	cimd_hosts: tuple[str, ...] = ("chatgpt.com", "claude.ai")
	central_url: str | None = None
	# Shared with Frappe Cloud, which signs the site it sends back with it.
	central_secret: str | None = None
	# Per app, by slug: its own https origin, and the OpenAI domain-verification token served there.
	app_origins: dict[str, str] = field(default_factory=dict)
	openai_challenges: dict[str, str] = field(default_factory=dict)

	@property
	def is_secure(self) -> bool:
		return urlsplit(self.issuer).scheme == "https"

	@property
	def central_ready(self) -> bool:
		"""Frappe Cloud is set up, and off local dev it signs the site it sends back."""
		return bool(self.central_url and (self.central_secret or not self.is_secure))


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
	"""Read settings from `GATEWAY_*` environment variables."""
	keys = parse_keys(env.get("GATEWAY_KEYS", ""))
	issuer = parse_issuer(env.get("GATEWAY_ISSUER", ""))
	central = env.get("GATEWAY_CENTRAL_URL", "")
	if central:
		central = parse_origin(central, "GATEWAY_CENTRAL_URL")
		if issuer.startswith("https://") and not central.startswith("https://"):
			raise ValueError("GATEWAY_CENTRAL_URL must use https in production")
	return Settings(
		issuer=issuer,
		keys=keys,
		current_key=next(iter(keys)),
		openai_challenge=env.get("GATEWAY_OPENAI_CHALLENGE") or None,
		docs_url=env.get("GATEWAY_DOCS_URL") or None,
		privacy_url=env.get("GATEWAY_PRIVACY_URL") or None,
		terms_url=env.get("GATEWAY_TERMS_URL") or None,
		cimd_hosts=parse_list(env.get("GATEWAY_CIMD_HOSTS", "chatgpt.com,claude.ai")),
		central_url=central or None,
		central_secret=parse_secret(env.get("GATEWAY_CENTRAL_SECRET", "")),
		app_origins=app_origins(env.get("GATEWAY_APP_ORIGINS", ""), issuer),
		openai_challenges=parse_pairs(env.get("GATEWAY_OPENAI_CHALLENGES", "")),
	)


def app_origins(value: str, issuer: str) -> dict[str, str]:
	origins = {slug: parse_origin(url, "GATEWAY_APP_ORIGINS") for slug, url in parse_pairs(value).items()}
	hosts = {urlsplit(origin).hostname for origin in origins.values()}
	if len(hosts) != len(origins):
		raise ValueError("Each app needs a distinct hostname")
	if issuer.startswith("https://") and any(not url.startswith("https://") for url in origins.values()):
		raise ValueError("App origins must use https in production")
	return origins


def parse_list(value: str) -> tuple[str, ...]:
	return tuple(part.strip().lower() for part in value.split(",") if part.strip())


def parse_pairs(value: str) -> dict[str, str]:
	"""`crm=value,helpdesk=value`."""
	pairs = (part.strip().partition("=") for part in value.split(",") if part.strip())
	return {key.strip().lower(): item.strip() for key, _, item in pairs if key.strip() and item.strip()}


def parse_issuer(issuer: str) -> str:
	"""The public origin, https except on localhost and `*.localhost` dev sites."""
	return parse_origin(issuer, "GATEWAY_ISSUER")


def parse_origin(value: str, name: str) -> str:
	"""Return a canonical, nonempty origin. Only local development permits HTTP."""
	value = value.strip().removesuffix("/")
	if not re.fullmatch(r"https?://[a-z0-9.-]+(?::[0-9]+)?", value, re.I | re.ASCII):
		raise ValueError(f"{name} must be a bare origin")
	parts = urlsplit(value)
	host = parts.hostname
	if not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in host.split(".")):
		raise ValueError(f"{name} has an invalid host")
	if parts.scheme == "http" and not is_local(host):
		raise ValueError(f"{name} must be an https origin")
	if parts.port == 0:
		raise ValueError(f"{name} has an invalid port")
	port = f":{parts.port}" if parts.port and parts.port != (443 if parts.scheme == "https" else 80) else ""
	return f"{parts.scheme}://{host}{port}"


def parse_secret(value: str) -> str | None:
	"""A shared secret long enough that it can't be guessed."""
	value = value.strip()
	if value and len(value) < MIN_SECRET_LENGTH:
		raise ValueError(f"GATEWAY_CENTRAL_SECRET must be at least {MIN_SECRET_LENGTH} characters")
	return value or None


def is_local(host: str) -> bool:
	return host == "localhost" or host.endswith(".localhost")


def parse_keys(value: str) -> dict[str, bytes]:
	"""`kid:base64url,kid:base64url`, newest first. Each key is 32 random bytes."""
	keys = {}
	for entry in filter(None, (part.strip() for part in value.split(","))):
		kid, _, encoded = entry.partition(":")
		key = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
		if not kid or len(key) != KEY_BYTES:
			raise ValueError(f"GATEWAY_KEYS entry {kid!r} must be kid:<32 bytes, base64url>")
		keys[kid] = key
	if not keys:
		raise ValueError("GATEWAY_KEYS is required")
	return keys
