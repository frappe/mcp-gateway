from mcp_gateway.apps import App
from mcp_gateway.config import Settings


def app_origin(settings: Settings, app: App) -> str:
	"""The app's own host when it has one, so each app can verify its domain with OpenAI on its own."""
	return settings.app_origins.get(app.slug, settings.issuer)


def app_prefix(settings: Settings, app: App) -> str:
	"""An app on its own host serves at the root, as `/mcp`. On the shared issuer it serves under `/<slug>`."""
	return "" if app.slug in settings.app_origins else f"/{app.slug}"


def resource_url(settings: Settings, app: App) -> str:
	return f"{app_origin(settings, app)}{app_prefix(settings, app)}/mcp"


def resource_metadata_url(settings: Settings, app: App) -> str:
	"""The standard RFC 9728 path. Some clients only fetch `/.well-known/` URLs through their own server."""
	return f"{app_origin(settings, app)}/.well-known/oauth-protected-resource{app_prefix(settings, app)}/mcp"


def protected_resource_metadata(settings: Settings, app: App) -> dict:
	"""RFC 9728 document for one app's MCP endpoint."""
	metadata = {
		"resource": resource_url(settings, app),
		"resource_name": app.name,
		"authorization_servers": [settings.issuer],
		"scopes_supported": [app.scope],
		"bearer_methods_supported": ["header"],
		"resource_documentation": settings.docs_url,
		"resource_policy_uri": settings.privacy_url,
		"resource_tos_uri": settings.terms_url,
	}
	return {key: value for key, value in metadata.items() if value}


def authorization_server_metadata(settings: Settings, apps: list[App]) -> dict:
	"""RFC 8414 document. CIMD with `none` makes Claude skip registration."""
	issuer = settings.issuer
	return {
		"issuer": issuer,
		"authorization_endpoint": f"{issuer}/authorize",
		"token_endpoint": f"{issuer}/token",
		"registration_endpoint": f"{issuer}/register",
		"revocation_endpoint": f"{issuer}/revoke",
		"response_types_supported": ["code"],
		"grant_types_supported": ["authorization_code", "refresh_token"],
		"code_challenge_methods_supported": ["S256"],
		"token_endpoint_auth_methods_supported": ["none"],
		"client_id_metadata_document_supported": True,
		"authorization_response_iss_parameter_supported": True,
		"scopes_supported": [*(app.scope for app in apps), "offline_access"],
	}
