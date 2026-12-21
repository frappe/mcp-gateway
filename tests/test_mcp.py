import json

import httpx
import pytest
from starlette.testclient import TestClient

from mcp_gateway.app import create_app
from mcp_gateway.config import Settings
from mcp_gateway.mcp import LATEST_VERSION, MCP_OFF, SITE_UNCONFIRMED, SITE_UNREACHABLE
from mcp_gateway.sites import MCP_PATH

ISSUER = "https://gateway.example.com"
RESOURCE = f"{ISSUER}/crm/mcp"
SITE = "acme.frappe.cloud"
RECORD = {
	"name": "CRM-LEAD-1",
	"lead_name": "Priya",
	"_user_tags": "x",
	"docstatus": 0,
	"notes": "<p>Call <b>Friday</b></p>",
}


class FakeSiteMcp:
	"""A site's MCP server. `reply` decides what it answers."""

	def __init__(self):
		self.calls = []
		self.reply = lambda body: httpx.Response(200, json=ok({"documents": [RECORD]}))

	def __call__(self, request: httpx.Request) -> httpx.Response:
		body = json.loads(request.content)
		self.calls.append((request, body))
		return self.reply(body)


def ok(structured: dict) -> dict:
	result = {
		"content": [{"type": "text", "text": json.dumps(structured)}],
		"structuredContent": structured,
		"isError": False,
	}
	return {"jsonrpc": "2.0", "id": 1, "result": result}


async def public(host):
	return ["93.184.216.34"]


async def private(host):
	return ["10.0.0.5"]


@pytest.fixture
def site():
	return FakeSiteMcp()


def make_client(site, resolver=public):
	settings = Settings(issuer=ISSUER, keys={"k1": b"k" * 32}, current_key="k1")
	app = create_app(settings, http=httpx.AsyncClient(transport=httpx.MockTransport(site)), resolver=resolver)
	claims = {
		"aud": RESOURCE,
		"site": SITE,
		"st": "site-token",
		"app": "crm",
		"client_id": "c",
		"scope": "crm",
	}
	token = app.state.sealer.seal("access", claims, ttl=60)
	return TestClient(app, base_url=ISSUER, headers={"Authorization": f"Bearer {token}"})


@pytest.fixture
def client(site):
	return make_client(site)


def rpc(client, method, params=None, headers=None, request_id=1):
	body = {"jsonrpc": "2.0", "method": method, "params": params or {}}
	if request_id is not None:
		body["id"] = request_id
	return client.post("/crm/mcp", json=body, headers=headers or {})


def call(client, name, arguments):
	return rpc(client, "tools/call", {"name": name, "arguments": arguments}).json()["result"]


def test_initialize(client):
	params = {
		"protocolVersion": "2025-06-18",
		"capabilities": {},
		"clientInfo": {"name": "Claude", "version": "1"},
	}
	result = rpc(client, "initialize", params).json()["result"]
	assert result["protocolVersion"] == "2025-11-25"
	assert result["serverInfo"]["name"] == "Frappe CRM"
	assert "Search with list_records" in result["instructions"]


def test_discover_on_the_latest_version(client):
	meta = {
		"io.modelcontextprotocol/protocolVersion": LATEST_VERSION,
		"io.modelcontextprotocol/clientCapabilities": {},
	}
	headers = {"MCP-Protocol-Version": LATEST_VERSION, "Mcp-Method": "server/discover"}
	result = rpc(client, "server/discover", {"_meta": meta}, headers).json()["result"]
	assert result["resultType"] == "complete"
	assert LATEST_VERSION in result["supportedVersions"]
	assert result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "Frappe CRM"


def test_latest_version_needs_matching_headers(client):
	response = rpc(client, "server/discover", {}, {"MCP-Protocol-Version": LATEST_VERSION})
	assert response.json()["error"]["code"] == -32020


def test_notifications_get_no_answer(client):
	response = rpc(client, "notifications/initialized", request_id=None)
	assert response.status_code == 202
	assert response.content == b""


def test_every_tool_is_labelled_for_review(client):
	tools = rpc(client, "tools/list").json()["result"]["tools"]
	assert len(tools) == 11
	assert "delete_record" not in {tool["name"] for tool in tools}
	for tool in tools:
		hints = tool["annotations"]
		assert tool["title"] and tool["description"].startswith("Use this")
		assert {type(hints[key]) for key in ("readOnlyHint", "destructiveHint", "openWorldHint")} == {bool}
		assert hints["openWorldHint"] is False
		assert tool["inputSchema"]["additionalProperties"] is False


def test_tool_list_drops_cache_fields_on_the_older_version(client):
	assert "ttlMs" not in rpc(client, "tools/list").json()["result"]


def test_list_records_calls_the_site_with_its_token(client, site):
	result = call(client, "list_records", {"doctype": "CRM Lead"})
	request, body = site.calls[-1]
	assert request.url.path == MCP_PATH and request.url.host == "93.184.216.34"
	assert request.headers["host"] == SITE and request.extensions["sni_hostname"] == SITE
	assert request.headers["authorization"] == "Bearer site-token"
	assert body["params"] == {"name": "list_documents", "arguments": {"doctype": "CRM Lead", "limit": 20}}
	assert result["structuredContent"] == {
		"documents": [{"name": "CRM-LEAD-1", "lead_name": "Priya", "notes": "Call Friday"}]
	}


@pytest.mark.parametrize(
	"name, arguments",
	[
		("list_records", {"doctype": "User"}),
		("list_records", {"doctype": "CRM Lead", "limit": 500}),
		("get_record", {"doctype": "CRM Lead"}),
		("update_record", {"doctype": "CRM Lead", "name": "x", "data": {}, "method": "frappe.client.delete"}),
	],
)
def test_bad_arguments_never_reach_the_site(client, site, name, arguments):
	result = call(client, name, arguments)
	assert result["isError"] is True
	assert site.calls == []


def test_unknown_tool_is_an_error(client, site):
	for name in ("delete_document", "call_method"):
		response = rpc(client, "tools/call", {"name": name, "arguments": {}})
		assert response.json()["error"]["code"] == -32601
	assert site.calls == []


def test_convert_returns_the_existing_deal_when_run_twice(client, site):
	call(client, "convert_lead_to_deal", {"lead": "CRM-LEAD-1"})
	arguments = site.calls[-1][1]["params"]["arguments"]
	assert arguments["method"] == "crm.fcrm.doctype.crm_lead.crm_lead.convert_to_deal"
	assert arguments["args"] == {"lead": "CRM-LEAD-1", "if_converted": "Return Existing"}


def test_site_rejecting_the_token_asks_the_app_to_sign_in_again(client, site):
	site.reply = lambda body: httpx.Response(401, json={})
	response = rpc(
		client, "tools/call", {"name": "get_record", "arguments": {"doctype": "CRM Lead", "name": "x"}}
	)
	assert response.status_code == 401
	assert 'error="invalid_token"' in response.headers["www-authenticate"]


def test_site_problems_become_readable_tool_errors(client, site):
	def down(body):
		raise httpx.ConnectError("down")

	cases = [
		(down, SITE_UNREACHABLE),
		(lambda body: httpx.Response(404, text="<html>Not Found</html>"), MCP_OFF),
		(
			lambda body: httpx.Response(
				200,
				json={
					"jsonrpc": "2.0",
					"id": 1,
					"result": {"isError": True, "content": [{"type": "text", "text": "Not permitted"}]},
				},
			),
			"Not permitted",
		),
	]
	for reply, message in cases:
		site.reply = reply
		result = call(client, "count_records", {"doctype": "CRM Deal"})
		assert result == {"content": [{"type": "text", "text": message}], "isError": True}


def test_site_on_a_private_network_is_never_called(site):
	result = call(make_client(site, resolver=private), "count_records", {"doctype": "CRM Deal"})
	assert result["content"][0]["text"] == SITE_UNREACHABLE
	assert site.calls == []


def test_exactly_one_read_only_profile_tool(client):
	tools = rpc(client, "tools/list").json()["result"]["tools"]
	profiles = [tool for tool in tools if tool.get("_meta", {}).get("openai/profile") is True]
	assert [tool["name"] for tool in profiles] == ["get_profile"]
	profile = profiles[0]
	assert profile["inputSchema"]["properties"] == {}
	assert profile["outputSchema"]["required"] == ["id"]
	assert profile["annotations"]["readOnlyHint"] is True


def test_profile_is_the_signed_in_user_on_this_site(client, site):
	site.reply = lambda body: httpx.Response(200, json=ok({"result": "jane@acme.test"}))
	result = call(client, "get_profile", {})
	assert site.calls[-1][1]["params"]["arguments"]["method"] == "frappe.auth.get_logged_user"
	assert result["structuredContent"] == {
		"id": f"{SITE}:jane@acme.test",
		"email": "jane@acme.test",
		"nickname": f"jane@acme.test on {SITE}",
	}


def test_profile_never_answers_for_a_guest(client, site):
	site.reply = lambda body: httpx.Response(200, json=ok({"result": "Guest"}))
	assert call(client, "get_profile", {})["isError"] is True


def test_tool_calls_never_touch_the_revocation_store(site):
	client = make_client(site)

	class Unavailable:
		async def valid(self, grant):
			raise AssertionError("tool calls must not query the revocation store")

	client.app.state.grants = Unavailable()
	assert not call(client, "count_records", {"doctype": "CRM Deal"})["isError"]


@pytest.mark.parametrize(
	("status", "message"),
	[(403, "Your roles do not allow MCP access"), (404, "Unknown MCP tool: convert_lead_to_deal")],
)
def test_a_sites_error_status_keeps_its_message(client, site, status, message):
	error = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32603, "message": message}}
	site.reply = lambda body: httpx.Response(status, json=error)
	assert call(client, "count_records", {"doctype": "CRM Deal"})["content"][0]["text"] == message


def test_a_timeout_after_sending_is_not_called_unreachable(client, site):
	def slow(body):
		raise httpx.ReadTimeout("slow")

	site.reply = slow
	text = call(client, "count_records", {"doctype": "CRM Deal"})["content"][0]["text"]
	assert text == SITE_UNCONFIRMED
