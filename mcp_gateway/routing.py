from collections.abc import Mapping

from mcp_gateway.apps import APPS
from mcp_gateway.config import Settings, load_settings

# Paths the gateway answers on a Frappe site. `/api/*`, `/.well-known/*` and assets stay Frappe's.
GATEWAY_PATHS = (
	"authorize",
	"token",
	"register",
	"revoke",
	"site/callback",
	"connect/return",
	"health",
	"favicon.ico",
)
APP_PATHS = ("mcp", "oauth-protected-resource")
# Frappe's OAuth endpoints, which the site's own discovery document names, and where each goes.
OAUTH_OVERRIDES = {
	"authorize": "/authorize",
	"get_token": "/token",
	"revoke_token": "/revoke",
	"register_client": "/register",
}


def is_gateway_path(path: str) -> bool:
	path = path.strip("/")
	return path in GATEWAY_PATHS or is_app_path(path)


def is_app_path(path: str) -> bool:
	"""`<app>/mcp` or `<app>/oauth-protected-resource` for a known app, or either at the root of an app's own host."""
	path = path.strip("/")
	slug, _, rest = path.partition("/")
	return path in APP_PATHS or (slug in APPS and rest in APP_PATHS)


def settings_from_site_config(conf: Mapping, site_url: str) -> Settings:
	"""Settings from `mcp_gateway_*` keys in site config. The issuer defaults to the site's URL."""
	env = {
		"GATEWAY_ISSUER": conf.get("mcp_gateway_issuer") or site_url,
		"GATEWAY_KEYS": conf.get("mcp_gateway_keys") or "",
		"GATEWAY_CENTRAL_URL": conf.get("mcp_gateway_central_url") or "",
		"GATEWAY_CENTRAL_SECRET": conf.get("mcp_gateway_central_secret") or "",
		"GATEWAY_OPENAI_CHALLENGE": conf.get("mcp_gateway_openai_challenge") or "",
		"GATEWAY_OPENAI_CHALLENGES": pairs(conf.get("mcp_gateway_openai_challenges")),
		"GATEWAY_APP_ORIGINS": pairs(conf.get("mcp_gateway_app_origins")),
		"GATEWAY_DOCS_URL": conf.get("mcp_gateway_docs_url") or "",
		"GATEWAY_PRIVACY_URL": conf.get("mcp_gateway_privacy_url") or "",
		"GATEWAY_TERMS_URL": conf.get("mcp_gateway_terms_url") or "",
	}
	return load_settings(env)


def pairs(value) -> str:
	"""Site config may hold `{"crm": "..."}` or the `crm=...` string the environment uses."""
	if isinstance(value, Mapping):
		return ",".join(f"{key}={item}" for key, item in value.items())
	return value or ""
