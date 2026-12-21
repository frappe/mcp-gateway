import hashlib
import hmac
import re
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest
from starlette.testclient import TestClient

from mcp_gateway.app import create_app
from mcp_gateway.config import Settings
from mcp_gateway.oauth import pkce_challenge
from mcp_gateway.sites import AUTHORIZE_PATH, REVOKE_PATH, TOKEN_PATH, normalize_site

ISSUER = "https://mcp.bom.frappe.cloud"
CENTRAL = "https://cloud.example.com"
SECRET = "s" * 32
RESOURCE = f"{ISSUER}/crm/mcp"
SITE = "acme.frappe.cloud"
REDIRECT = "https://claude.ai/api/mcp/auth_callback"
CHATGPT = "https://chatgpt.com/oauth/client.json"
CHATGPT_REDIRECT = "https://chatgpt.com/connector_platform_oauth_redirect"
VERIFIER = "v" * 50


class FakeSite:
	"""A CRM site's OAuth endpoints. Codes and refresh tokens work once, as on Frappe."""

	def __init__(self):
		self.requests = []
		self.codes = {"site-code"}
		self.refresh_tokens = {"site-refresh-1"}
		self.revoke_status = 200

	def __call__(self, request: httpx.Request) -> httpx.Response:
		self.requests.append(request)
		if request.url.host == "chatgpt.com":
			return httpx.Response(
				200,
				json={"client_id": CHATGPT, "client_name": "ChatGPT", "redirect_uris": [CHATGPT_REDIRECT]},
			)
		form = parse_qs(request.content.decode())
		if request.url.path == REVOKE_PATH:
			return httpx.Response(self.revoke_status)
		return self.token(form)

	def token(self, form: dict) -> httpx.Response:
		used = form.get("code", form.get("refresh_token"))[0]
		pool = self.codes if "code" in form else self.refresh_tokens
		if used not in pool:
			return httpx.Response(400, json={"error": "invalid_grant"})
		pool.discard(used)
		count = len(self.requests)
		self.refresh_tokens.add(f"site-refresh-{count}")
		body = {
			"access_token": f"site-access-{count}",
			"refresh_token": f"site-refresh-{count}",
			"expires_in": 3600,
		}
		return httpx.Response(200, json=body)

	def last_form(self) -> dict:
		return {key: values[0] for key, values in parse_qs(self.requests[-1].content.decode()).items()}


async def public(host):
	return ["93.184.216.34"]


async def private(host):
	return ["10.0.0.5"]


@pytest.fixture
def site():
	return FakeSite()


def make_client(site, resolver=public, **overrides):
	overrides = {"central_url": CENTRAL, "central_secret": SECRET} | overrides
	settings = Settings(issuer=ISSUER, keys={"k1": b"k" * 32}, current_key="k1", **overrides)
	app = create_app(settings, http=httpx.AsyncClient(transport=httpx.MockTransport(site)), resolver=resolver)
	return TestClient(app, base_url=ISSUER, follow_redirects=False)


@pytest.fixture
def client(site):
	return make_client(site)


def registered(client) -> str:
	return client.post("/register", json={"client_name": "Claude", "redirect_uris": [REDIRECT]}).json()[
		"client_id"
	]


def authorize_params(client_id: str, **overrides) -> dict:
	params = {
		"response_type": "code",
		"client_id": client_id,
		"redirect_uri": REDIRECT,
		"state": "xyz",
		"code_challenge": pkce_challenge(VERIFIER),
		"code_challenge_method": "S256",
		"resource": RESOURCE,
		"scope": "crm",
	}
	return params | overrides


def consent_token(page) -> str:
	return re.search(r"name=['\"]consent['\"] value=['\"]([^'\"]+)", page.text).group(1)


def query(response) -> dict:
	return {key: values[0] for key, values in parse_qs(urlsplit(response.headers["location"]).query).items()}


def approve(client, site_address=SITE, action="frappe_cloud", client_id=None):
	"""Allow on the consent page, then come back from Frappe Cloud with the site."""
	page = client.get("/authorize", params=authorize_params(client_id or registered(client)))
	response = client.post("/authorize", data={"consent": consent_token(page), "action": action})
	if action != "frappe_cloud":
		return response
	return client.get(signed(query(response)["return_to"], site_address))


def signed(return_to: str, site: str, secret: str = SECRET) -> str:
	"""The way back as Frappe Cloud sends it."""
	signature = hmac.new(secret.encode(), f"{return_to}\n{site}".encode(), hashlib.sha256).hexdigest()
	return f"{return_to}&{urlencode({'site': site, 'site_signature': signature})}"


def sign_in(client) -> tuple[str, str]:
	"""Runs the browser part. Returns the client ID and the code ChatGPT or Claude would receive."""
	client_id = registered(client)
	sent_to_site = approve(client, client_id=client_id)
	back = client.get("/site/callback", params={"code": "site-code", "state": query(sent_to_site)["state"]})
	return client_id, query(back)["code"]


def exchange(client, client_id, code, verifier=VERIFIER):
	form = {"grant_type": "authorization_code", "code": code, "client_id": client_id}
	form |= {"redirect_uri": REDIRECT, "code_verifier": verifier, "resource": RESOURCE}
	return client.post("/token", data=form)


def test_openai_app_review_can_register(client):
	response = client.post(
		"/register", json={"redirect_uris": ["https://platform.openai.com/apps-manage/oauth"]}
	)
	assert response.status_code == 201


def test_registration_refuses_other_return_addresses(client):
	response = client.post("/register", json={"redirect_uris": ["https://evil.example.com/callback"]})
	assert response.status_code == 400


def test_unknown_client_or_return_address_never_redirects(client):
	for params in (authorize_params("someone"), authorize_params(registered(client), redirect_uri=CHATGPT)):
		response = client.get("/authorize", params=params)
		assert response.status_code == 400
		assert "location" not in response.headers


def test_request_without_pkce_goes_back_with_an_error(client):
	response = client.get(
		"/authorize", params=authorize_params(registered(client), code_challenge_method="plain")
	)
	assert query(response) == {"error": "invalid_request", "state": "xyz", "iss": ISSUER}


def test_consent_page_names_the_app_and_cannot_be_framed(client):
	page = client.get("/authorize", params=authorize_params(registered(client)))
	assert "Claude wants access to Frappe CRM" in page.text
	assert "#D97757" in page.text
	assert "claude.ai" in page.text
	assert page.headers["x-frame-options"] == "DENY"
	assert "__Host-gw_consent" in page.headers["set-cookie"]


def test_a_client_only_named_claude_does_not_get_claudes_logo(client):
	loopback = "http://127.0.0.1:33418/callback"
	client_id = client.post("/register", json={"client_name": "Claude", "redirect_uris": [loopback]}).json()[
		"client_id"
	]
	page = client.get("/authorize", params=authorize_params(client_id, redirect_uri=loopback))
	assert "Claude wants access to Frappe CRM" in page.text
	assert "#D97757" not in page.text
	assert "<span class='mark client'>C</span>" in page.text


def test_consent_from_another_browser_is_refused(client, site):
	page = client.get("/authorize", params=authorize_params(registered(client)))
	response = make_client(site).post(
		"/authorize", data={"consent": consent_token(page), "action": "frappe_cloud"}
	)
	assert response.status_code == 400
	assert "location" not in response.headers


def test_cancel_goes_back_with_access_denied(client):
	assert query(approve(client, action="cancel")) == {
		"error": "access_denied",
		"state": "xyz",
		"iss": ISSUER,
	}


@pytest.mark.parametrize(
	"address",
	[
		"localhost",
		"acme.frappe.cloud:8443",
		"acme.frappe.cloud/x",
		"user@acme.frappe.cloud",
		"mcp.bom.frappe.cloud",
	],
)
def test_only_site_addresses(client, address):
	response = approve(client, site_address=address)
	assert response.status_code == 400
	assert "returned a site this connection" in response.text


@pytest.mark.parametrize("address", ["crm.frappe.io", "https://crm.acme.com/"])
def test_sites_on_their_own_domain(client, address):
	location = urlsplit(approve(client, site_address=address).headers["location"])
	assert (location.hostname, location.path) == (normalize_site(address), AUTHORIZE_PATH)


def test_the_gateway_app_hosts_are_refused(site):
	client = make_client(site, app_origins={"crm": "https://crm.mcp.frappe.cloud"})
	params = authorize_params(registered(client), resource="https://crm.mcp.frappe.cloud/mcp")
	page = client.get("/authorize", params=params)
	response = client.post("/authorize", data={"consent": consent_token(page), "action": "frappe_cloud"})
	return_to = query(response)["return_to"]
	assert client.get(f"{return_to}&site=crm.mcp.frappe.cloud").status_code == 400


def test_site_on_a_private_network_is_refused(site):
	assert approve(make_client(site, resolver=private)).status_code == 400


def test_frappe_cloud_site_goes_to_its_sign_in(client):
	response = approve(client, site_address="https://Acme.frappe.cloud/")
	location = urlsplit(response.headers["location"])
	assert (location.scheme, location.hostname, location.path) == ("https", SITE, AUTHORIZE_PATH)
	sent = query(response)
	assert sent["client_id"] == "mcp-gateway"
	assert sent["redirect_uri"] == f"{ISSUER}/site/callback"
	assert sent["code_challenge_method"] == "S256"
	assert "__Host-gw_flow" in response.headers["set-cookie"]


def test_callback_with_another_state_is_refused(client):
	approve(client)
	response = client.get("/site/callback", params={"code": "site-code", "state": "forged"})
	assert response.status_code == 400


def test_callback_without_the_flow_cookie_is_refused(client, site):
	state = query(approve(client))["state"]
	assert (
		make_client(site).get("/site/callback", params={"code": "site-code", "state": state}).status_code
		== 400
	)


def test_callback_works_once(client):
	state = query(approve(client))["state"]
	assert client.get("/site/callback", params={"code": "site-code", "state": state}).status_code == 302
	assert client.get("/site/callback", params={"code": "site-code", "state": state}).status_code == 400


def test_denied_on_the_site_goes_back_with_access_denied(client):
	state = query(approve(client))["state"]
	response = client.get("/site/callback", params={"error": "access_denied", "state": state})
	assert query(response) == {"error": "access_denied", "state": "xyz", "iss": ISSUER}


def test_code_exchange_gives_a_working_access_token(client, site):
	client_id, code = sign_in(client)
	tokens = exchange(client, client_id, code).json()
	sent = site.last_form()
	assert sent["code"] == "site-code"
	assert sent["client_id"] == "mcp-gateway"
	assert sent["redirect_uri"] == f"{ISSUER}/site/callback"
	assert tokens["token_type"] == "Bearer"
	assert "site-access" not in tokens["access_token"]
	headers = {"Authorization": f"Bearer {tokens['access_token']}"}
	ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
	assert client.post("/crm/mcp", json=ping, headers=headers).json()["result"] == {}


def test_site_gets_the_verifier_for_the_challenge_it_was_sent(client, site):
	client_id = registered(client)
	sent_to_site = approve(client, client_id=client_id)
	back = client.get("/site/callback", params={"code": "site-code", "state": query(sent_to_site)["state"]})
	exchange(client, client_id, query(back)["code"])
	assert pkce_challenge(site.last_form()["code_verifier"]) == query(sent_to_site)["code_challenge"]


def test_wrong_verifier_or_client_is_refused(client):
	client_id, code = sign_in(client)
	assert exchange(client, client_id, code, verifier="w" * 50).json() == {"error": "invalid_grant"}
	assert exchange(client, registered(client), code).json() == {"error": "invalid_grant"}


def test_a_code_works_once(client):
	client_id, code = sign_in(client)
	assert exchange(client, client_id, code).status_code == 200
	assert exchange(client, client_id, code).json() == {"error": "invalid_grant"}


def test_refresh_rotates_and_a_used_refresh_token_is_refused(client):
	client_id, code = sign_in(client)
	first = exchange(client, client_id, code).json()["refresh_token"]
	form = {"grant_type": "refresh_token", "refresh_token": first, "client_id": client_id}
	second = client.post("/token", data=form)
	assert second.status_code == 200
	assert second.json()["refresh_token"] != first
	assert client.post("/token", data=form).json() == {"error": "invalid_grant"}


def test_unknown_grant_is_refused(client):
	assert client.post("/token", data={"grant_type": "password"}).json() == {
		"error": "unsupported_grant_type"
	}


def test_revoke_revokes_at_the_site(client, site):
	client_id, code = sign_in(client)
	access = exchange(client, client_id, code).json()["access_token"]
	assert client.post("/revoke", data={"token": access}).status_code == 200
	assert site.requests[-1].url.path == REVOKE_PATH
	assert site.last_form()["token"].startswith("site-access")
	assert client.post("/revoke", data={"token": "not-ours"}).status_code == 200


@pytest.mark.parametrize("status", [400, 500, 503])
def test_a_revoke_the_site_did_not_confirm_is_retryable(client, site, status):
	client_id, code = sign_in(client)
	refresh = exchange(client, client_id, code).json()["refresh_token"]
	site.revoke_status = status
	response = client.post("/revoke", data={"token": refresh})
	assert response.status_code == 503
	assert response.json() == {"error": "temporarily_unavailable"}


def test_a_revoke_that_cannot_reach_the_site_is_retryable(site):
	client = make_client(site)
	client_id, code = sign_in(client)
	access = exchange(client, client_id, code).json()["access_token"]

	def unreachable(request):
		raise httpx.ConnectError("down", request=request)

	client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(unreachable))
	assert client.post("/revoke", data={"token": access}).status_code == 503


def test_chatgpt_signs_in_with_its_metadata_document(client):
	page = client.get("/authorize", params=authorize_params(CHATGPT, redirect_uri=CHATGPT_REDIRECT))
	assert "ChatGPT wants access to Frappe CRM" in page.text


def test_token_path_is_the_frappe_one(client, site):
	client_id, code = sign_in(client)
	exchange(client, client_id, code)
	assert site.requests[-1].url.path == TOKEN_PATH


@pytest.mark.parametrize(
	"uri",
	[
		"http://user@localhost:8000/cb",
		"http://localhost:8000/cb#x",
		"http://localhost:80000/cb",
		"https://chatgpt.com/connector/oauth/%2e%2e",
		"https://chatgpt.com/connector/oauth/abc#x",
	],
)
def test_reject_ambiguous_callbacks(client, uri):
	assert client.post("/register", json={"redirect_uris": [uri]}).status_code == 400


@pytest.mark.parametrize("field,value", [("resource", "https://other.example/mcp"), ("scope", "helpdesk")])
def test_refresh_keeps_the_original_authorization(client, site, field, value):
	client_id, code = sign_in(client)
	tokens = exchange(client, client_id, code).json()
	form = {
		"grant_type": "refresh_token",
		"client_id": client_id,
		"refresh_token": tokens["refresh_token"],
		field: value,
	}
	before = len(site.requests)
	assert client.post("/token", data=form).status_code == 400
	assert len(site.requests) == before


def test_callback_before_site_selection_is_rejected(client):
	page = client.get("/authorize", params=authorize_params(registered(client)))
	client.post("/authorize", data={"consent": consent_token(page), "action": "frappe_cloud"})
	assert client.get("/site/callback").status_code == 400


def test_invalid_pkce_syntax_is_rejected(client):
	params = authorize_params(registered(client), code_challenge="short")
	assert query(client.get("/authorize", params=params))["error"] == "invalid_request"


@pytest.mark.parametrize("kind", ["access_token", "refresh_token"])
@pytest.mark.parametrize("upstream", [200, 503])
def test_disconnect_blocks_refresh_for_the_entire_grant_even_on_site_failure(client, site, kind, upstream):
	client_id, code = sign_in(client)
	first = exchange(client, client_id, code).json()
	form = {"grant_type": "refresh_token", "client_id": client_id, "refresh_token": first["refresh_token"]}
	second = client.post("/token", data=form).json()
	site.revoke_status = upstream
	assert client.post("/revoke", data={"token": first[kind]}).status_code == upstream
	before = len(site.requests)
	for tokens in (first, second):
		form["refresh_token"] = tokens["refresh_token"]
		assert client.post("/token", data=form).json() == {"error": "invalid_grant"}
	assert len(site.requests) == before


def test_legacy_refresh_upgrades_without_reconnecting(client):
	claims = {"app": "crm", "resource": RESOURCE, "site": SITE, "scope": "crm", "client_id": "c"}
	legacy = client.app.state.sealer.seal("refresh", claims | {"srt": "site-refresh-1"}, 60)
	form = {"grant_type": "refresh_token", "client_id": "c", "refresh_token": legacy}
	tokens = client.post("/token", data=form).json()
	access = client.app.state.sealer.open("access", tokens["access_token"])
	assert access["grant"] == client.app.state.sealer.open("refresh", tokens["refresh_token"])["grant"]
	assert client.post("/revoke", data={"token": legacy}).status_code == 200
	form["refresh_token"] = tokens["refresh_token"]
	assert client.post("/token", data=form).status_code == 400


def test_one_ai_app_address_can_register_many_users(client):
	for _ in range(200):
		response = client.post("/register", json={"client_name": "Claude", "redirect_uris": [REDIRECT]})
		assert response.status_code == 201


def test_the_consent_page_shows_the_apps_icon(client):
	page = client.get("/authorize", params=authorize_params(registered(client)))
	assert "<link rel='icon' type='image/svg+xml' href='data:image/svg+xml,%3Csvg" in page.text
	assert "img-src data:" in page.headers["content-security-policy"]
