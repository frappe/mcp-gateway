import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest


class Answered(Exception):
	def __init__(self, response):
		self.response = response


@pytest.fixture
def bridge():
	frappe = SimpleNamespace(whitelist=lambda **kwargs: lambda function: function)
	path = Path(__file__).parents[1] / "mcp_gateway" / "frappe_bridge.py"
	spec = importlib.util.spec_from_file_location("gateway_bridge_test", path)
	module = importlib.util.module_from_spec(spec)
	modules = {
		"frappe": frappe,
		"werkzeug.wrappers": SimpleNamespace(Response=object),
		"werkzeug.exceptions": SimpleNamespace(HTTPException=Answered),
	}
	with patch.dict("sys.modules", modules):
		spec.loader.exec_module(module)
	return module


@pytest.mark.parametrize(
	"path", ["/crm/mcp", "/crm/oauth-protected-resource", "/mcp", "/oauth-protected-resource"]
)
def test_renderer_preserves_gateway_path_after_crm_spa_resolution(bridge, monkeypatch, path):
	bridge.frappe.request = SimpleNamespace(path=path)
	monkeypatch.setattr(bridge, "forward", lambda forwarded: forwarded)
	renderer = bridge.GatewayPage("crm")
	assert renderer.can_render()
	assert renderer.render() == path


@pytest.mark.parametrize("path", ["/crm", "/crm/leads", "/desk", "/api/method/ping"])
def test_renderer_leaves_other_requests_to_frappe(bridge, path):
	bridge.frappe.request = SimpleNamespace(path=path)
	assert not bridge.GatewayPage("crm").can_render()


@pytest.mark.parametrize(
	"path",
	[
		"/.well-known/openai-apps-challenge",
		"/.well-known/oauth-protected-resource",
		"/.well-known/oauth-protected-resource/mcp",
		"/.well-known/oauth-protected-resource/crm/mcp",
		"/.well-known/oauth-authorization-server",
	],
)
def test_gateway_well_known_is_answered_before_frappe_handles_it(bridge, monkeypatch, path):
	bridge.frappe.request = SimpleNamespace(method="GET", path=path)
	monkeypatch.setattr(bridge, "forward", lambda forwarded: f"gateway:{forwarded}")
	with pytest.raises(Answered) as answered:
		bridge.serve_well_known()
	assert answered.value.response == f"gateway:{path}"


@pytest.mark.parametrize(
	("method", "path"),
	[
		("GET", "/.well-known/openid-configuration"),
		("GET", "/crm"),
		("GET", "/.well-known/oauth-protected-resources"),
		("POST", "/.well-known/openai-apps-challenge"),
		("POST", "/.well-known/oauth-protected-resource"),
	],
)
def test_other_requests_pass_the_well_known_hook(bridge, method, path):
	bridge.frappe.request = SimpleNamespace(method=method, path=path)
	assert bridge.serve_well_known() is None


KEY = "k1:" + "a" * 43


@pytest.fixture
def built(bridge, monkeypatch):
	"""The settings each gateway build was made with."""
	settings = []
	monkeypatch.setattr(
		"mcp_gateway.app.create_app",
		lambda value: settings.append(value) or SimpleNamespace(state=SimpleNamespace()),
	)
	monkeypatch.setattr(bridge, "ASGIMiddleware", lambda app: SimpleNamespace(app=app))
	bridge._apps.clear()
	bridge.frappe.local = SimpleNamespace(site="mcp.bom.frappe.cloud")
	bridge.frappe.conf = {"mcp_gateway_keys": KEY}
	return settings


def test_issuer_is_the_site_not_the_request(bridge, built):
	bridge.gateway()
	assert built[-1].issuer == "https://mcp.bom.frappe.cloud"


def test_host_name_sets_the_issuer(bridge, built):
	bridge.frappe.conf["host_name"] = "http://localhost:8765/"
	bridge.gateway()
	assert built[-1].issuer == "http://localhost:8765"


def test_gateway_is_rebuilt_only_when_its_config_changes(bridge, built):
	first = bridge.gateway()
	bridge.frappe.conf["maintenance_mode"] = 0
	assert bridge.gateway() is first
	bridge.frappe.conf["mcp_gateway_central_url"] = "https://dashboard.frappe.io"
	assert bridge.gateway() is not first
	assert built[-1].central_url == "https://dashboard.frappe.io"
