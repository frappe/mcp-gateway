import io
import json
from urllib.parse import urlencode

import frappe
from a2wsgi import ASGIMiddleware
from werkzeug.exceptions import HTTPException
from werkzeug.wrappers import Response

from mcp_gateway.grants import SiteGrants
from mcp_gateway.limits import MAX_OAUTH, MAX_REQUEST
from mcp_gateway.routing import OAUTH_OVERRIDES, is_app_path, is_gateway_path, settings_from_site_config

SERVICE_USER = "mcp-gateway@service.example"
OPENAI_CHALLENGE_PATH = "/.well-known/openai-apps-challenge"
RESOURCE_METADATA_PATH = "/.well-known/oauth-protected-resource"
AUTHORIZATION_SERVER_PATH = "/.well-known/oauth-authorization-server"
_apps: dict[str, tuple[tuple[str, str], ASGIMiddleware]] = {}


def gateway() -> ASGIMiddleware:
	"""The gateway app for this site, rebuilt when its `mcp_gateway_*` config changes."""
	site, config = frappe.local.site, (site_url(), gateway_config())
	cached = _apps.get(site)
	if not cached or cached[0] != config:
		from mcp_gateway.app import create_app

		gateway_app = create_app(settings_from_site_config(frappe.conf, site_url()))
		gateway_app.state.grants = SiteGrants(site)
		app = ASGIMiddleware(gateway_app)
		cached = _apps[site] = (config, app)
	return cached[1]


def gateway_config() -> str:
	return json.dumps(
		{k: v for k, v in frappe.conf.items() if k.startswith("mcp_gateway_")}, sort_keys=True, default=str
	)


def site_url() -> str:
	"""`host_name`, else https on the site's name. Never the request's host, which may carry an internal port."""
	return (frappe.conf.get("host_name") or f"https://{frappe.local.site}").rstrip("/")


def forward(path: str) -> Response:
	"""Run the request through the gateway at `path`. Frappe may have read the body already."""
	request = frappe.request
	limit = MAX_REQUEST if path.endswith("/mcp") else MAX_OAUTH
	if (request.content_length or 0) > limit:
		return Response(status=413)
	body = request.get_data(cache=True) or urlencode(list(request.form.items(multi=True))).encode()
	environ = dict(request.environ)
	environ.update({"PATH_INFO": path, "wsgi.input": io.BytesIO(body), "CONTENT_LENGTH": str(len(body))})
	return Response.from_app(gateway(), environ)


class GatewayPage:
	"""Page renderer for the gateway's own paths, such as `/crm/mcp` and `/site/callback`."""

	def __init__(self, path: str, http_status_code: int | None = None):
		# Frappe may resolve /crm/mcp to CRM's /crm SPA before choosing a renderer.
		self.path = frappe.request.path.strip("/")

	def can_render(self) -> bool:
		return is_gateway_path(self.path)

	def render(self) -> Response:
		return forward(f"/{self.path}")


def serve_well_known():
	"""Frappe answers every GET under `/.well-known/` itself, before page renderers, so the gateway
	answers its own there from `before_request`: OpenAI's token, the resource metadata and its own
	authorization server document, which names the gateway's endpoints and its CIMD support."""
	path = frappe.request.path
	if frappe.request.method == "GET" and is_gateway_well_known(path):
		raise HTTPException(response=forward(path))


def is_gateway_well_known(path: str) -> bool:
	return path in (
		OPENAI_CHALLENGE_PATH,
		RESOURCE_METADATA_PATH,
		AUTHORIZATION_SERVER_PATH,
	) or path.startswith(f"{RESOURCE_METADATA_PATH}/")


def allow_gateway_tokens():
	"""Frappe refuses a bearer token it did not issue. On an app's MCP path the gateway checks its own,
	so the request runs as a user with no roles."""
	authorization = frappe.get_request_header("Authorization", "")
	if frappe.session.user != "Guest" or not authorization.lower().startswith("bearer "):
		return
	if is_app_path(frappe.request.path):
		frappe.set_user(SERVICE_USER)


def oauth_endpoint(name: str):
	@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
	def endpoint(*args, **kwargs):
		return forward(OAUTH_OVERRIDES[name])

	endpoint.__name__ = name
	return endpoint


authorize = oauth_endpoint("authorize")
get_token = oauth_endpoint("get_token")
revoke_token = oauth_endpoint("revoke_token")
register_client = oauth_endpoint("register_client")


def after_install():
	"""A user with no roles for gateway requests, and the site's OAuth discovery pointing at the gateway."""
	if not frappe.db.exists("User", SERVICE_USER):
		frappe.get_doc(
			doctype="User",
			email=SERVICE_USER,
			first_name="MCP Gateway",
			user_type="Website User",
			send_welcome_email=0,
		).insert(ignore_permissions=True)
	settings = frappe.get_single("OAuth Settings")
	settings.show_auth_server_metadata = 1
	settings.enable_dynamic_client_registration = 1
	settings.show_protected_resource_metadata = 0
	settings.save(ignore_permissions=True)
