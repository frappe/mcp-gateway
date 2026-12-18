import httpx
import pytest
from starlette.testclient import TestClient
from test_mcp import ISSUER, SITE, FakeSiteMcp, ok, public

from mcp_gateway.app import create_app
from mcp_gateway.apps import APPS
from mcp_gateway.config import Settings

INITIALIZE = {
	"protocolVersion": "2025-06-18",
	"capabilities": {},
	"clientInfo": {"name": "Claude", "version": "1"},
}


def app_client(site, slug):
	settings = Settings(issuer=ISSUER, keys={"k1": b"k" * 32}, current_key="k1")
	app = create_app(settings, http=httpx.AsyncClient(transport=httpx.MockTransport(site)), resolver=public)
	claims = {
		"aud": f"{ISSUER}/{slug}/mcp",
		"site": SITE,
		"st": "site-token",
		"app": slug,
		"client_id": "c",
		"scope": slug,
	}
	token = app.state.sealer.seal("access", claims, ttl=60)
	return TestClient(app, base_url=ISSUER, headers={"Authorization": f"Bearer {token}"})


def rpc(client, slug, method, params=None):
	body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
	return client.post(f"/{slug}/mcp", json=body).json()["result"]


def forwarded(slug, tool, arguments):
	site = FakeSiteMcp()
	site.reply = lambda body: httpx.Response(200, json=ok({"result": {}}))
	rpc(app_client(site, slug), slug, "tools/call", {"name": tool, "arguments": arguments})
	return site.calls[-1][1]["params"]


@pytest.mark.parametrize("slug", ["helpdesk", "lms", "erpnext", "builder"])
def test_each_app_serves_its_own_tools_and_none_deletes(slug):
	app = APPS[slug]
	client = app_client(FakeSiteMcp(), slug)

	assert rpc(client, slug, "initialize", INITIALIZE)["serverInfo"]["name"] == app.name
	tools = rpc(client, slug, "tools/list")["tools"]
	names = [tool["name"] for tool in tools]
	assert names == [tool.name for tool in app.tools]
	assert len(set(names)) == len(names)
	assert not any("delete" in name for name in names)
	for tool in tools:
		assert tool["securitySchemes"] == [{"type": "oauth2", "scopes": [slug]}]
		assert tool["inputSchema"]["additionalProperties"] is False


def test_a_helpdesk_token_does_not_open_the_crm():
	client = app_client(FakeSiteMcp(), "helpdesk")
	response = client.post("/crm/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
	assert response.status_code == 401


def test_ticket_reply_calls_the_ticket_method_that_emails_the_customer():
	params = forwarded("helpdesk", "reply_to_ticket", {"name": "1024", "message": "<p>Fixed</p>"})
	assert params == {
		"name": "call_document_method",
		"arguments": {
			"doctype": "HD Ticket",
			"name": "1024",
			"method": "reply_via_agent",
			"args": {"message": "<p>Fixed</p>"},
		},
	}


def test_ticket_conversation_reads_only_emails_notes_and_status():
	arguments = forwarded("helpdesk", "get_ticket_conversation", {"name": "1024"})["arguments"]
	assert arguments["method"] == "frappe.desk.form.activity.get_activity_timeline"
	assert arguments["args"]["doctype"] == "HD Ticket"


def test_reply_is_marked_destructive_so_the_ai_app_asks_first():
	assert APPS["helpdesk"].tool("reply_to_ticket").destructive


def test_enrolling_calls_the_lms_bulk_method():
	params = forwarded("lms", "enroll_in_course", {"course": "python", "members": ["a@example.com"]})
	assert params["arguments"] == {
		"method": "lms.lms.api.enroll_students_in_course",
		"args": {"course": "python", "members": ["a@example.com"]},
	}


def test_enrolling_more_than_fifty_never_reaches_the_site():
	site = FakeSiteMcp()
	members = [f"{n}@example.com" for n in range(51)]
	result = rpc(
		app_client(site, "lms"),
		"lms",
		"tools/call",
		{"name": "enroll_in_course", "arguments": {"course": "python", "members": members}},
	)
	assert result["isError"] is True
	assert site.calls == []


@pytest.mark.parametrize("tool", ["create_record", "update_record"])
def test_erpnext_documents_cannot_be_submitted_from_an_ai_app(tool):
	site = FakeSiteMcp()
	arguments = {"doctype": "Sales Invoice", "name": "SINV-1", "data": {"customer": "Acme", "docstatus": 1}}
	if tool == "create_record":
		arguments.pop("name")
	result = rpc(app_client(site, "erpnext"), "erpnext", "tools/call", {"name": tool, "arguments": arguments})
	assert result["isError"] is True
	assert site.calls == []


def test_erpnext_drafts_still_reach_the_site():
	params = forwarded("erpnext", "create_record", {"doctype": "Sales Order", "data": {"customer": "Acme"}})
	assert params == {
		"name": "create_document",
		"arguments": {"doctype": "Sales Order", "data": {"customer": "Acme"}},
	}


def test_stock_balance_asks_the_site_for_one_item_in_one_warehouse():
	params = forwarded("erpnext", "get_stock_balance", {"item_code": "WIDGET", "warehouse": "Stores - AC"})
	assert params["arguments"] == {
		"method": "erpnext.stock.utils.get_stock_balance",
		"args": {"item_code": "WIDGET", "warehouse": "Stores - AC"},
	}


def test_publishing_a_builder_page_calls_its_publish_method():
	params = forwarded("builder", "publish_page", {"name": "page-1"})
	assert params == {
		"name": "call_document_method",
		"arguments": {"doctype": "Builder Page", "name": "page-1", "method": "publish", "args": {}},
	}
	assert APPS["builder"].tool("publish_page").destructive


def test_a_builder_snapshot_carries_its_label():
	arguments = forwarded("builder", "snapshot_page", {"name": "page-1", "label": "Before hero edit"})[
		"arguments"
	]
	assert arguments["method"] == "create_manual_snapshot"
	assert arguments["args"] == {"label": "Before hero edit"}


def test_only_tools_that_reach_outside_the_site_are_open_world():
	open_world = {
		(slug, tool.name)
		for slug, app in APPS.items()
		for tool in app.tools
		if tool.definition(app.scope)["annotations"]["openWorldHint"]
	}
	assert open_world == {("helpdesk", "reply_to_ticket"), ("builder", "publish_page")}


def test_crm_consent_names_every_type_its_tools_can_write():
	from mcp_gateway.tools import CRM_DOCTYPES

	access = APPS["crm"].access.lower()
	named = {
		"CRM Lead": "leads",
		"CRM Deal": "deals",
		"Contact": "contacts",
		"CRM Organization": "organizations",
		"FCRM Note": "notes",
		"CRM Task": "tasks",
		"CRM Call Log": "call logs",
	}
	for doctype in CRM_DOCTYPES:
		assert named.get(doctype, "crm settings") in access, doctype
