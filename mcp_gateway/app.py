from pathlib import Path
from urllib.parse import urlsplit

import httpx
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from mcp_gateway.apps import APPS, App
from mcp_gateway.clients import ClientResolver, is_loopback
from mcp_gateway.config import Settings, load_settings
from mcp_gateway.grants import GrantStoreUnavailable, LocalGrants, grant_id
from mcp_gateway.limits import RateLimits, RequestLimits, rate_limited
from mcp_gateway.mcp import SiteRejectedToken, handle
from mcp_gateway.metadata import (
	app_origin,
	authorization_server_metadata,
	protected_resource_metadata,
	resource_metadata_url,
	resource_url,
)
from mcp_gateway.oauth import authorize, connect_return, register_client, revoke, site_callback, token
from mcp_gateway.sites import Resolver, outbound_client, resolve_host
from mcp_gateway.tokens import InvalidToken, Sealer

INVALID_REQUEST = -32600
ASSETS = Path(__file__).parent / "assets"


SITE_TIMEOUT = 8


def create_app(
	settings: Settings | None = None, http: httpx.AsyncClient | None = None, resolver: Resolver | None = None
) -> Starlette:
	"""`http` and `resolver` reach the network: tests pass fakes."""
	settings = settings or load_settings()
	app = Starlette(routes=routes(), exception_handlers={GrantStoreUnavailable: unavailable})
	app.add_middleware(RequestLimits)
	app.state.rates = RateLimits()
	app.state.grants = LocalGrants()
	app.state.settings = settings
	app.state.sealer = Sealer(settings.keys, settings.current_key)
	app.state.http = http or outbound_client(SITE_TIMEOUT)
	app.state.resolver = resolver or resolve_host
	app.state.clients = ClientResolver(app.state.sealer, app.state.http, settings.cimd_hosts)
	return app


async def unavailable(request, error):
	return JSONResponse({"error": "temporarily_unavailable"}, 503, headers={"Cache-Control": "no-store"})


def routes() -> list[Route]:
	return [
		Route("/health", health),
		Route("/favicon.ico", favicon),
		Route("/.well-known/oauth-authorization-server", authorization_server),
		Route("/.well-known/oauth-protected-resource/{app}/mcp", protected_resource),
		Route("/.well-known/oauth-protected-resource/mcp", protected_resource),
		Route("/.well-known/oauth-protected-resource", protected_resource),
		Route("/{app}/oauth-protected-resource", protected_resource),
		Route("/.well-known/openai-apps-challenge", openai_challenge),
		Route("/register", register_client, methods=["POST"]),
		Route("/authorize", authorize, methods=["GET", "POST"]),
		Route("/connect/return", connect_return),
		Route("/site/callback", site_callback),
		Route("/token", token, methods=["POST"]),
		Route("/revoke", revoke, methods=["POST"]),
		Route("/{app}/mcp", mcp, methods=["GET", "HEAD", "POST"]),
		Route("/oauth-protected-resource", protected_resource),
		Route("/mcp", mcp, methods=["GET", "HEAD", "POST"]),
	]


async def health(request: Request) -> Response:
	return JSONResponse({"status": "ok"})


async def favicon(request: Request) -> Response:
	"""An app host's icon: its PNG when the gateway ships one, else its SVG mark."""
	app = get_app(request)
	png = ASSETS / f"{app.slug}.png"
	if png.exists():
		return Response(png.read_bytes(), media_type="image/png", headers=ICON_CACHE)
	if app.logo_svg:
		return Response(app.logo_svg, media_type="image/svg+xml", headers=ICON_CACHE)
	raise HTTPException(404)


ICON_CACHE = {"Cache-Control": "public, max-age=86400"}


async def authorization_server(request: Request) -> Response:
	return JSONResponse(authorization_server_metadata(request.app.state.settings, list(APPS.values())))


async def protected_resource(request: Request) -> Response:
	app = get_app(request)
	return JSONResponse(protected_resource_metadata(request.app.state.settings, app))


async def openai_challenge(request: Request) -> Response:
	"""OpenAI verifies one plugin per host, so each app's host answers with that app's token."""
	settings = request.app.state.settings
	host = request.url.hostname
	challenge = next(
		(
			settings.openai_challenges[app.slug]
			for app in APPS.values()
			if app.slug in settings.openai_challenges and urlsplit(app_origin(settings, app)).hostname == host
		),
		settings.openai_challenge,
	)
	return PlainTextResponse(challenge) if challenge else PlainTextResponse("Not Found", 404)


async def mcp(request: Request) -> Response:
	"""MCP endpoint. Every POST needs an access token made by this gateway for this app."""
	app = get_app(request)
	if not trusted_origin(request, app):
		return jsonrpc_error(None, INVALID_REQUEST, "Origin not allowed", status=403)
	if request.method == "HEAD":
		return Response()
	if request.method == "GET":
		return Response(status_code=405, headers={"Allow": "POST"})
	try:
		claims = await access_claims(request, app)
		if not request.app.state.rates.allowed(grant_id(claims), "mcp"):
			return rate_limited()
		return await handle(request, app, claims)
	except InvalidToken, SiteRejectedToken:
		return unauthorized(request, app)


def trusted_origin(request: Request, app: App) -> bool:
	"""MCP over HTTP: a browser's Origin must be ours, an AI app's, or loopback. Server calls send none."""
	origin = request.headers.get("origin")
	if origin is None:
		return True
	settings = request.app.state.settings
	if len(request.headers.getlist("origin")) != 1:
		return False
	if origin in (settings.issuer, app_origin(settings, app)):
		return True
	if is_loopback(origin) and not urlsplit(origin).path:
		return True
	return origin in {"https://chatgpt.com", "https://claude.ai"}


async def access_claims(request: Request, app: App) -> dict:
	"""The access token's claims, if it is ours, current, and made for this app's endpoint."""
	scheme, _, token = request.headers.get("authorization", "").partition(" ")
	if scheme.lower() != "bearer" or not token:
		raise InvalidToken
	claims = request.app.state.sealer.open("access", token.strip())
	if claims.get("app") != app.slug or claims.get("aud") != resource_url(request.app.state.settings, app):
		raise InvalidToken
	if not await request.app.state.grants.valid(grant_id(claims)):
		raise InvalidToken
	return claims


def unauthorized(request: Request, app: App) -> Response:
	settings = request.app.state.settings
	challenge = f'Bearer resource_metadata="{resource_metadata_url(settings, app)}", scope="{app.scope}"'
	if request.headers.get("authorization"):
		challenge += ', error="invalid_token"'
	response = jsonrpc_error(None, INVALID_REQUEST, "Authentication required", status=401)
	response.headers["WWW-Authenticate"] = challenge
	return response


def jsonrpc_error(request_id, code: int, message: str, status: int = 200) -> Response:
	body = {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}
	return JSONResponse(body, status_code=status)


def served_here(request: Request, app: App) -> bool:
	"""`/<app>/...` answers on the issuer and on that app's own host, not on another app's."""
	settings = request.app.state.settings
	hosts = {urlsplit(settings.issuer).hostname, urlsplit(app_origin(settings, app)).hostname}
	return request.url.hostname in hosts


def get_app(request: Request) -> App:
	"""The app named in the path, or at the root, the app whose own host this is."""
	if "app" in request.path_params:
		app = APPS.get(request.path_params["app"])
		if app and not served_here(request, app):
			app = None
	else:
		settings = request.app.state.settings
		app = next(
			(
				app
				for app in APPS.values()
				if settings.app_origins.get(app.slug)
				and urlsplit(app_origin(settings, app)).hostname == request.url.hostname
			),
			None,
		)
	if app:
		return app
	raise HTTPException(404)
