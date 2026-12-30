from urllib.parse import urlsplit

import httpx
import pytest
from starlette.testclient import TestClient
from test_oauth import (
	ISSUER,
	SECRET,
	SITE,
	FakeSite,
	authorize_params,
	consent_token,
	public,
	query,
	registered,
	signed,
)

from mcp_gateway.app import create_app
from mcp_gateway.config import Settings
from mcp_gateway.sites import AUTHORIZE_PATH

CENTRAL = "https://cloud.example.com"


def make_client(central_url=CENTRAL, central_secret=SECRET):
	settings = Settings(
		issuer=ISSUER,
		keys={"k1": b"k" * 32},
		current_key="k1",
		central_url=central_url,
		central_secret=central_secret,
	)
	http = httpx.AsyncClient(transport=httpx.MockTransport(FakeSite()))
	return TestClient(
		create_app(settings, http=http, resolver=public), base_url=ISSUER, follow_redirects=False
	)


@pytest.fixture
def client():
	return make_client()


def to_frappe_cloud(client):
	page = client.get("/authorize", params=authorize_params(registered(client)))
	return client.post("/authorize", data={"consent": consent_token(page), "action": "frappe_cloud"})


def test_consent_offers_frappe_cloud_and_a_site_address(client):
	page = client.get("/authorize", params=authorize_params(registered(client)))
	assert "value='frappe_cloud'" in page.text
	assert "name='site'" in page.text
	assert "<details class='site'>" in page.text


def test_consent_needs_frappe_cloud_set_up():
	other = make_client(central_url=None)
	assert other.get("/authorize", params=authorize_params(registered(other))).status_code == 503


def test_an_unsigned_site_continues_without_the_frappe_cloud_secret():
	other = make_client(central_secret=None)
	return_to = query(to_frappe_cloud(other))["return_to"]
	location = urlsplit(other.get(f"{return_to}&site={SITE}").headers["location"])
	assert (location.hostname, location.path) == (SITE, AUTHORIZE_PATH)


def test_frappe_cloud_sign_in_carries_the_way_back(client):
	response = to_frappe_cloud(client)
	location = urlsplit(response.headers["location"])
	sent = query(response)
	assert f"{location.scheme}://{location.netloc}{location.path}" == f"{CENTRAL}/dashboard/onboarding/site"
	assert sent["product"] == "crm"
	assert sent["utm_source"] == "claude"
	assert sent["return_to"].startswith(f"{ISSUER}/connect/return?flow=")


@pytest.mark.parametrize(
	("name", "redirect", "source"),
	[
		("ChatGPT", "https://chatgpt.com/connector_platform_oauth_redirect", "chatgpt"),
		("My connector", "https://chatgpt.com/connector_platform_oauth_redirect", "chatgpt"),
		("Claude", "https://claude.ai/api/mcp/auth_callback", "claude"),
		("Cursor", "http://127.0.0.1:8976/callback", "mcp"),
	],
)
def test_utm_source_names_the_ai_app(client, name, redirect, source):
	client_id = client.post("/register", json={"client_name": name, "redirect_uris": [redirect]}).json()[
		"client_id"
	]
	page = client.get("/authorize", params=authorize_params(client_id, redirect_uri=redirect))
	response = client.post("/authorize", data={"consent": consent_token(page), "action": "frappe_cloud"})
	assert query(response)["utm_source"] == source


def test_return_with_the_site_continues_to_its_sign_in(client):
	return_to = query(to_frappe_cloud(client))["return_to"]
	response = client.get(signed(return_to, SITE))
	location = urlsplit(response.headers["location"])
	assert (location.hostname, location.path) == (SITE, AUTHORIZE_PATH)


def test_return_needs_the_matching_flow_value(client):
	to_frappe_cloud(client)
	assert client.get(f"/connect/return?flow=forged&site={SITE}").status_code == 400


def test_return_from_another_browser_is_refused(client):
	return_to = query(to_frappe_cloud(client))["return_to"]
	assert make_client().get(signed(return_to, SITE)).status_code == 400


def test_return_with_a_bad_site_is_refused(client):
	return_to = query(to_frappe_cloud(client))["return_to"]
	assert client.get(signed(return_to, "localhost")).status_code == 400


def test_a_site_signed_by_frappe_cloud_continues_to_its_sign_in():
	client = make_client()
	return_to = query(to_frappe_cloud(client))["return_to"]
	location = urlsplit(client.get(signed(return_to, SITE)).headers["location"])
	assert (location.hostname, location.path) == (SITE, AUTHORIZE_PATH)


def test_the_sites_own_copy_of_the_signed_site_is_accepted():
	client = make_client()
	return_to = query(to_frappe_cloud(client))["return_to"]
	assert client.get(f"{signed(return_to, SITE)}&site={SITE}").status_code == 303


@pytest.mark.parametrize(
	"tamper",
	[
		lambda return_to: f"{return_to}&site={SITE}",
		lambda return_to: signed(return_to, SITE).replace(SITE, "other.example.com"),
		lambda return_to: signed(return_to, SITE, secret="g" * 32),
		lambda return_to: f"{signed(return_to, SITE)}&site=other.example.com",
	],
	ids=["unsigned", "edited site", "wrong secret", "disagreeing copy"],
)
def test_a_site_frappe_cloud_did_not_sign_is_refused(tamper):
	client = make_client()
	return_to = query(to_frappe_cloud(client))["return_to"]
	assert client.get(tamper(return_to)).status_code == 400
