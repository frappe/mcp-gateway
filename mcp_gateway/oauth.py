import base64
import hashlib
import hmac
import re
import secrets
from urllib.parse import urlencode, urlsplit

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from mcp_gateway.apps import APPS, App
from mcp_gateway.clients import Client, InvalidClient, is_loopback, register
from mcp_gateway.grants import grant_id
from mcp_gateway.metadata import resource_url
from mcp_gateway.pages import Consent, consent_page, error_page
from mcp_gateway.sites import (
	AUTHORIZE_PATH,
	REVOKE_PATH,
	TOKEN_PATH,
	InvalidSite,
	ensure_public,
	normalize_site,
	post_to_site,
	site_url,
	typed_host,
)
from mcp_gateway.tokens import InvalidToken

CONSENT_TTL = 1800
FLOW_TTL = 1800
CODE_TTL = 60
ACCESS_MAX_TTL = 3600
REFRESH_TTL = 90 * 86400
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
REQUEST_FIELDS = ("client_id", "redirect_uri", "state", "code_challenge")
CODE_FIELDS = (
	"client_id",
	"redirect_uri",
	"code_challenge",
	"scope",
	"resource",
	"app",
	"site",
	"site_verifier",
)
TOKEN_FIELDS = ("client_id", "scope", "resource", "app", "site")
EXPIRED = "This page expired. Start again from your AI app."
NOT_SET_UP = "Frappe Cloud sign in is not set up on this gateway yet."
SITE_NOT_FOUND = "We couldn't find that site. Check the address and try again."


class OAuthError(Exception):
	def __init__(self, code: str, status: int = 400):
		self.code = code
		self.status = status


def matches(value: str, expected: str) -> bool:
	return value.isascii() and hmac.compare_digest(value, expected)


def pkce_challenge(verifier: str) -> str:
	digest = hashlib.sha256(verifier.encode()).digest()
	return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def add_query(url: str, **params: str | None) -> str:
	query = urlencode({key: value for key, value in params.items() if value})
	return f"{url}{'&' if '?' in url else '?'}{query}"


def callback_url(request: Request) -> str:
	return f"{request.app.state.settings.issuer}/site/callback"


def cookie_name(request: Request, name: str) -> str:
	return f"__Host-{name}" if request.app.state.settings.is_secure else name


def set_cookie(request: Request, response: Response, name: str, value: str, max_age: int) -> None:
	secure = request.app.state.settings.is_secure
	response.set_cookie(
		cookie_name(request, name), value, max_age, path="/", secure=secure, httponly=True, samesite="lax"
	)


def clear_cookie(request: Request, response: Response, name: str) -> None:
	secure = request.app.state.settings.is_secure
	response.delete_cookie(cookie_name(request, name), path="/", secure=secure, httponly=True, samesite="lax")


def redirect_error(request: Request, redirect_uri: str, error: str, state: str | None) -> Response:
	location = add_query(redirect_uri, error=error, state=state, iss=request.app.state.settings.issuer)
	return RedirectResponse(location, 302)


async def register_client(request: Request) -> Response:
	"""Dynamic client registration that saves nothing."""
	try:
		registration = register(request.app.state.sealer, await request.json())
	except ValueError, AttributeError, InvalidClient, RecursionError:
		return JSONResponse({"error": "invalid_redirect_uri"}, 400, headers=NO_STORE)
	return JSONResponse(registration, 201, headers=NO_STORE)


async def authorize(request: Request) -> Response:
	"""GET shows the consent page. POST is the person's answer."""
	if request.method == "POST":
		return await approve(request)
	params = request.query_params
	if len(params.multi_items()) != len(params):
		return error_page("Repeated authorization parameter.")
	try:
		client = await request.app.state.clients.resolve(params.get("client_id", ""))
	except InvalidClient:
		return error_page("This app is not allowed to connect.")
	redirect_uri = params.get("redirect_uri", "")
	if not client.allows(redirect_uri):
		return error_page("This app's return address is not allowed.")
	try:
		app, scope = requested_app(request, params)
		check_code_request(params)
	except OAuthError as error:
		return redirect_error(request, redirect_uri, error.code, params.get("state"))
	return show_consent(request, client, app, scope)


def requested_app(request: Request, params) -> tuple[App, str]:
	"""The app named by `resource`, or by `scope` when a client sends no resource."""
	settings = request.app.state.settings
	resource = params.get("resource")
	scopes = set(params.get("scope", "").split())
	matches = [
		app
		for app in APPS.values()
		if resource_url(settings, app) == resource or (not resource and app.scope in scopes)
	]
	if len(matches) != 1:
		raise OAuthError("invalid_target" if resource else "invalid_scope")
	if not scopes <= {matches[0].scope, "offline_access"}:
		raise OAuthError("invalid_scope")
	return matches[0], " ".join(sorted(scopes | {matches[0].scope}))


def check_code_request(params) -> None:
	if params.get("response_type") != "code":
		raise OAuthError("unsupported_response_type")
	if params.get("code_challenge_method") != "S256" or not re.fullmatch(
		r"[A-Za-z0-9_-]{43}", params.get("code_challenge", "")
	):
		raise OAuthError("invalid_request")


def show_consent(request: Request, client: Client, app: App, scope: str) -> Response:
	nonce = secrets.token_urlsafe(16)
	claims = {field: request.query_params.get(field) for field in REQUEST_FIELDS} | {
		"client_name": client.name,
		"scope": scope,
		"app": app.slug,
		"resource": resource_url(request.app.state.settings, app),
		"nonce": nonce,
	}
	consent = request.app.state.sealer.seal("consent", claims, CONSENT_TTL)
	response = render_consent(request, claims, consent)
	response.headers.update(NO_STORE)
	set_cookie(request, response, "gw_consent", nonce, CONSENT_TTL)
	return response


def render_consent(request: Request, claims: dict, token: str, site: str = "", error: str = "") -> Response:
	settings = request.app.state.settings
	if not settings.central_ready:
		return error_page(NOT_SET_UP, 503, APPS[claims["app"]])
	redirect_uri = claims["redirect_uri"]
	consent = Consent(
		app=APPS[claims["app"]],
		client_name=claims["client_name"],
		redirect_host=urlsplit(redirect_uri).hostname or redirect_uri,
		token=token,
		loopback=is_loopback(redirect_uri),
		terms_url=settings.terms_url,
		privacy_url=settings.privacy_url,
		site=site,
		error=error,
	)
	return consent_page(consent)


async def approve(request: Request) -> Response:
	form = await request.form()
	try:
		claims = request.app.state.sealer.open("consent", str(form.get("consent", "")))
	except InvalidToken:
		return error_page(EXPIRED)
	if not matches(request.cookies.get(cookie_name(request, "gw_consent"), ""), claims["nonce"]):
		return error_page(EXPIRED)
	if form.get("action") == "frappe_cloud" and request.app.state.settings.central_ready:
		return to_frappe_cloud(request, claims)
	if form.get("action") == "site":
		return await to_typed_site(request, claims, str(form["consent"]), str(form.get("site", ""))[:500])
	return redirect_error(request, claims["redirect_uri"], "access_denied", claims["state"])


async def to_typed_site(request: Request, claims: dict, consent: str, address: str) -> Response:
	"""Straight to the sign in of the site the person typed, for sites their Frappe Cloud account does not list."""
	try:
		host = await checked_site(request, typed_host(address))
	except InvalidSite:
		return render_consent(request, claims, consent, address, SITE_NOT_FOUND)
	return start_site_sign_in(request, claims, host)


async def checked_site(request: Request, address: str) -> str:
	"""Any public host except the gateway's own."""
	settings = request.app.state.settings
	host = normalize_site(address)
	if host in {urlsplit(origin).hostname for origin in (settings.issuer, *settings.app_origins.values())}:
		raise InvalidSite
	await ensure_public(host, request.app.state.resolver)
	return host


def to_frappe_cloud(request: Request, claims: dict) -> Response:
	"""Frappe Cloud's onboarding signs the person in and picks or creates their site, then sends them to /connect/return with
	their site. The `flow` value must match the cookie, so nobody can send someone else's site."""
	settings = request.app.state.settings
	return_nonce = secrets.token_urlsafe(16)
	flow = {key: value for key, value in claims.items() if key != "nonce"} | {"return_nonce": return_nonce}
	query = {
		"product": APPS[claims["app"]].central_product,
		"return_to": return_url(settings, return_nonce),
		"utm_source": client_source(claims),
	}
	response = RedirectResponse(f"{settings.central_url}/dashboard/onboarding/site?{urlencode(query)}", 303)
	set_cookie(request, response, "gw_flow", request.app.state.sealer.seal("flow", flow, FLOW_TTL), FLOW_TTL)
	clear_cookie(request, response, "gw_consent")
	return response


def return_url(settings, return_nonce: str) -> str:
	return f"{settings.issuer}/connect/return?{urlencode({'flow': return_nonce})}"


def client_source(claims: dict) -> str:
	"""`claude` or `chatgpt` from the client's name or redirect host, else `mcp`."""
	client = f"{claims['client_name']} {urlsplit(claims['redirect_uri']).hostname or ''}".lower()
	return next((source for source in ("chatgpt", "claude") if source in client), "mcp")


async def connect_return(request: Request) -> Response:
	"""Back from Frappe Cloud with the person's site."""
	try:
		flow = request.app.state.sealer.open("flow", request.cookies.get(cookie_name(request, "gw_flow"), ""))
	except InvalidToken:
		return error_page(EXPIRED)
	if not flow.get("return_nonce") or not matches(
		request.query_params.get("flow", ""), flow["return_nonce"]
	):
		return error_page("This sign in did not match. Start again from your AI app.")
	try:
		host = await checked_site(request, central_site(request, flow["return_nonce"]))
	except InvalidSite:
		return error_page("Frappe Cloud returned a site this connection can't use.", app=APPS[flow["app"]])
	return start_site_sign_in(request, flow, host)


def central_site(request: Request, return_nonce: str) -> str:
	"""The site Frappe Cloud chose: its signature over the way back and the site must match. Only a local dev
	gateway without a secret skips it. The site may add its own copy of `site`, which must agree."""
	settings = request.app.state.settings
	sites = set(request.query_params.getlist("site"))
	if len(sites) != 1:
		raise InvalidSite
	site = sites.pop()
	if settings.central_secret:
		message = f"{return_url(settings, return_nonce)}\n{site}".encode()
		expected = hmac.new(settings.central_secret.encode(), message, hashlib.sha256).hexdigest()
		if not matches(request.query_params.get("site_signature", ""), expected):
			raise InvalidSite
	return site


def start_site_sign_in(request: Request, claims: dict, host: str) -> Response:
	"""Send the person to their site's own OAuth, keeping the request in an encrypted cookie."""
	verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
	flow = {key: value for key, value in claims.items() if key not in ("nonce", "return_nonce")}
	flow |= {"site": host, "site_state": state, "site_verifier": verifier}
	query = {
		"response_type": "code",
		"client_id": APPS[claims["app"]].site_client_id,
		"redirect_uri": callback_url(request),
		"scope": "all",
		"state": state,
		"code_challenge": pkce_challenge(verifier),
		"code_challenge_method": "S256",
	}
	response = RedirectResponse(f"{site_url(host, AUTHORIZE_PATH)}?{urlencode(query)}", 303)
	set_cookie(request, response, "gw_flow", request.app.state.sealer.seal("flow", flow, FLOW_TTL), FLOW_TTL)
	clear_cookie(request, response, "gw_consent")
	return response


async def site_callback(request: Request) -> Response:
	"""Back from the site. The state must match the cookie, which is then dropped, so it works once."""
	try:
		flow = request.app.state.sealer.open("flow", request.cookies.get(cookie_name(request, "gw_flow"), ""))
	except InvalidToken:
		return error_page(EXPIRED)
	if not flow.get("site_state") or not matches(request.query_params.get("state", ""), flow["site_state"]):
		return error_page("This sign in did not match. Start again from your AI app.")
	response = callback_redirect(request, flow)
	clear_cookie(request, response, "gw_flow")
	return response


def callback_redirect(request: Request, flow: dict) -> Response:
	site_code = request.query_params.get("code")
	if request.query_params.get("error") or not site_code:
		return redirect_error(request, flow["redirect_uri"], "access_denied", flow["state"])
	claims = {key: flow[key] for key in CODE_FIELDS} | {"site_code": site_code}
	code = request.app.state.sealer.seal("code", claims, CODE_TTL)
	issuer = request.app.state.settings.issuer
	return RedirectResponse(add_query(flow["redirect_uri"], code=code, state=flow["state"], iss=issuer), 302)


async def token(request: Request) -> Response:
	form = await request.form()
	if len(form.multi_items()) != len(form) or any(not isinstance(v, str) for v in form.values()):
		return JSONResponse({"error": "invalid_request"}, 400, headers=NO_STORE)
	grant = {"authorization_code": exchange_code, "refresh_token": refresh}.get(str(form.get("grant_type")))
	try:
		if not grant:
			raise OAuthError("unsupported_grant_type")
		return JSONResponse(await grant(request, form), headers=NO_STORE)
	except OAuthError as error:
		return JSONResponse({"error": error.code}, error.status, headers=NO_STORE)


async def exchange_code(request: Request, form) -> dict:
	claims = open_sealed(request, "code", form.get("code"))
	given = (form.get("client_id"), form.get("redirect_uri"), form.get("resource") or claims["resource"])
	if given != (claims["client_id"], claims["redirect_uri"], claims["resource"]):
		raise OAuthError("invalid_grant")
	verifier = str(form.get("code_verifier", ""))
	if not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier) or not matches(
		pkce_challenge(verifier), claims["code_challenge"]
	):
		raise OAuthError("invalid_grant")
	data = {
		"grant_type": "authorization_code",
		"code": claims["site_code"],
		"redirect_uri": callback_url(request),
		"client_id": APPS[claims["app"]].site_client_id,
		"code_verifier": claims["site_verifier"],
	}
	return issue(request, claims, await site_token(request, claims["site"], data))


async def refresh(request: Request, form) -> dict:
	"""The site rotates its refresh token, so a used one is refused there."""
	claims = open_sealed(request, "refresh", form.get("refresh_token"))
	if form.get("client_id") != claims["client_id"]:
		raise OAuthError("invalid_grant")
	if claims["resource"] != resource_url(request.app.state.settings, APPS[claims["app"]]):
		raise OAuthError("invalid_grant")
	if form.get("resource", claims["resource"]) != claims["resource"]:
		raise OAuthError("invalid_target")
	if set(str(form.get("scope", claims["scope"])).split()) != set(claims["scope"].split()):
		raise OAuthError("invalid_scope")
	claims["grant"] = grant_id(claims)
	if not await request.app.state.grants.valid(claims["grant"]):
		raise OAuthError("invalid_grant")
	site_client_id = APPS[claims["app"]].site_client_id
	data = {"grant_type": "refresh_token", "refresh_token": claims["srt"], "client_id": site_client_id}
	tokens = await site_token(request, claims["site"], data)
	if not await request.app.state.grants.valid(claims["grant"]):
		raise OAuthError("invalid_grant")
	return issue(request, claims, tokens)


def open_sealed(request: Request, purpose: str, value) -> dict:
	try:
		return request.app.state.sealer.open(purpose, str(value or ""))
	except InvalidToken as error:
		raise OAuthError("invalid_grant") from error


async def site_token(request: Request, host: str, data: dict) -> dict:
	try:
		response = await post_to_site(
			request.app.state.http, host, TOKEN_PATH, request.app.state.resolver, data=data
		)
	except (InvalidSite, httpx.HTTPError) as error:
		raise OAuthError("temporarily_unavailable", 503) from error
	if response.status_code >= 500:
		raise OAuthError("temporarily_unavailable", 503)
	try:
		tokens = response.json() if response.status_code == 200 else {}
	except ValueError, RecursionError:
		tokens = {}
	if not isinstance(tokens, dict) or not tokens.get("access_token"):
		raise OAuthError("invalid_grant")
	return tokens


def access_lifetime(tokens):
	try:
		ttl = int(tokens.get("expires_in", ACCESS_MAX_TTL))
	except (TypeError, ValueError, OverflowError) as error:
		raise OAuthError("invalid_grant") from error
	if (
		ttl <= 0
		or not isinstance(tokens["access_token"], str)
		or not re.fullmatch(r"[!-~]+", tokens["access_token"])
		or not isinstance(tokens.get("refresh_token", ""), str)
	):
		raise OAuthError("invalid_grant")
	return min(ttl, ACCESS_MAX_TTL)


def issue(request: Request, claims: dict, site_tokens: dict) -> dict:
	"""Lock the site's tokens inside this gateway's own tokens."""
	sealer = request.app.state.sealer
	ttl = access_lifetime(site_tokens)
	carried = {key: claims[key] for key in TOKEN_FIELDS}
	carried["grant"] = claims.get("grant") or secrets.token_urlsafe(32)
	access = carried | {"aud": claims["resource"], "st": site_tokens["access_token"]}
	tokens = {
		"access_token": sealer.seal("access", access, ttl),
		"token_type": "Bearer",
		"expires_in": ttl,
		"scope": claims["scope"],
	}
	if site_tokens.get("refresh_token"):
		tokens["refresh_token"] = sealer.seal(
			"refresh", carried | {"srt": site_tokens["refresh_token"]}, REFRESH_TTL
		)
	return tokens


async def revoke(request: Request) -> Response:
	"""RFC 7009: revoke at the site when the token is ours. A token that isn't ours gets 200; one the site did
	not confirm revoking gets a retryable 503, so the client doesn't report a disconnect that didn't happen."""
	value = str((await request.form()).get("token", ""))
	for purpose, field, hint in (("access", "st", "access_token"), ("refresh", "srt", "refresh_token")):
		try:
			claims = request.app.state.sealer.open(purpose, value)
		except InvalidToken:
			continue
		await request.app.state.grants.revoke(grant_id(claims))
		if not await revoke_on_site(request, claims, claims[field], hint):
			return JSONResponse({"error": "temporarily_unavailable"}, 503, headers=NO_STORE)
		break
	return Response(headers=NO_STORE)


async def revoke_on_site(request: Request, claims: dict, site_token_value: str, hint: str) -> bool:
	data = {
		"token": site_token_value,
		"token_type_hint": hint,
		"client_id": APPS[claims["app"]].site_client_id,
	}
	try:
		response = await post_to_site(
			request.app.state.http, claims["site"], REVOKE_PATH, request.app.state.resolver, data=data
		)
	except InvalidSite, httpx.HTTPError:
		return False
	return response.is_success
