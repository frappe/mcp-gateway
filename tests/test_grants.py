import asyncio
from unittest.mock import Mock

from test_mcp import FakeSiteMcp, make_client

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


def test_database_outage_fails_closed_without_forwarding():
	site = FakeSiteMcp()
	client = make_client(site)
	store = SiteGrants("test")
	store._transaction = Mock(side_effect=ConnectionError)
	client.app.state.grants = store
	response = client.post("/crm/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
	assert response.status_code == 503
	assert not site.calls
