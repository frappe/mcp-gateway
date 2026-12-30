from urllib.parse import urlsplit

import pytest
from test_oauth import (
	ISSUER,
	SITE,
	FakeSite,
	authorize_params,
	consent_token,
	exchange,
	make_client,
	private,
	query,
	registered,
)

from mcp_gateway.sites import AUTHORIZE_PATH


@pytest.fixture
def client():
	return make_client(FakeSite())


def enter_site(client, address, client_id=None):
	page = client.get("/authorize", params=authorize_params(client_id or registered(client)))
	return client.post("/authorize", data={"consent": consent_token(page), "action": "site", "site": address})


@pytest.mark.parametrize(
	"address",
	[
		SITE,
		" Acme.frappe.cloud/ ",
		f"https://{SITE}",
		f"http://{SITE}",
		f"https://{SITE}/crm/leads?view=1#top",
	],
)
def test_a_typed_site_goes_to_its_own_sign_in(client, address):
	response = enter_site(client, address)
	location = urlsplit(response.headers["location"])
	assert (location.scheme, location.hostname, location.path) == ("https", SITE, AUTHORIZE_PATH)
	assert query(response)["redirect_uri"] == f"{ISSUER}/site/callback"


def test_a_typed_site_signs_in_to_the_end(client):
	client_id = registered(client)
	state = query(enter_site(client, SITE, client_id))["state"]
	back = client.get("/site/callback", params={"code": "site-code", "state": state})
	assert exchange(client, client_id, query(back)["code"]).status_code == 200


@pytest.mark.parametrize(
	"address",
	["", "localhost", "10.0.0.5:8000", f"{SITE}:8443", f"user@{SITE}", "mcp.bom.frappe.cloud", "acme cloud"],
)
def test_a_bad_address_asks_again(client, address):
	response = enter_site(client, address)
	assert response.status_code == 400
	assert "location" not in response.headers
	assert "<details class='site' open>" in response.text
	assert "find that site" in response.text


def test_a_site_on_a_private_network_is_refused():
	response = enter_site(make_client(FakeSite(), resolver=private), SITE)
	assert response.status_code == 400
	assert "location" not in response.headers


def test_a_bad_address_can_be_corrected(client):
	page = enter_site(client, "localhost")
	data = {"consent": consent_token(page), "action": "site", "site": SITE}
	assert urlsplit(client.post("/authorize", data=data).headers["location"]).hostname == SITE


def test_the_typed_address_is_escaped(client):
	page = enter_site(client, "'><script>alert(1)</script>")
	assert "<script>alert(1)" not in page.text


def test_a_typed_site_from_another_browser_is_refused(client):
	page = client.get("/authorize", params=authorize_params(registered(client)))
	data = {"consent": consent_token(page), "action": "site", "site": SITE}
	response = make_client(FakeSite()).post("/authorize", data=data)
	assert response.status_code == 400
	assert "location" not in response.headers
