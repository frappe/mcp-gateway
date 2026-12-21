import asyncio
from unittest.mock import Mock

from test_oauth import FakeSite, exchange, sign_in
from test_oauth import make_client as make_oauth_client

from mcp_gateway.grants import SiteGrants


def test_workers_share_revocations_across_restarts(monkeypatch):
	revoked = set()

	def transaction(self, grant, revoke):
		if revoke:
			revoked.add((self.site, grant))
		return (self.site, grant) in revoked

	monkeypatch.setattr(SiteGrants, "_transaction", transaction)
	asyncio.run(SiteGrants("one").revoke("grant"))
	assert not asyncio.run(SiteGrants("one").valid("grant"))
	assert asyncio.run(SiteGrants("two").valid("grant"))


def test_database_outage_fails_refresh_closed_without_calling_the_site():
	site = FakeSite()
	client = make_oauth_client(site)
	client_id, code = sign_in(client)
	refresh = exchange(client, client_id, code).json()["refresh_token"]
	store = SiteGrants("test")
	store._transaction = Mock(side_effect=ConnectionError)
	client.app.state.grants = store
	before = len(site.requests)
	form = {"grant_type": "refresh_token", "client_id": client_id, "refresh_token": refresh}
	assert client.post("/token", data=form).status_code == 503
	assert len(site.requests) == before
