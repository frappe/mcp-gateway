import base64

import pytest

from mcp_gateway.routing import is_app_path, is_gateway_path, settings_from_site_config

KEY = base64.urlsafe_b64encode(b"k" * 32).decode().rstrip("=")


def test_gateway_paths():
	for path in (
		"/authorize",
		"token",
		"/site/callback",
		"/crm/mcp",
		"crm/oauth-protected-resource/",
		"/favicon.ico",
	):
		assert is_gateway_path(path)
	for path in ("/app", "/api/method/ping", "/crm", "/insights/mcp", "/crm/mcp/x", "/login"):
		assert not is_gateway_path(path)


def test_only_known_apps_get_bearer_tokens_through():
	assert is_app_path("/crm/mcp")
	assert not is_app_path("/authorize")


def test_settings_default_the_issuer_to_the_site():
	settings = settings_from_site_config({"mcp_gateway_keys": f"k1:{KEY}"}, "https://mcp.bom.frappe.cloud")
	assert settings.issuer == "https://mcp.bom.frappe.cloud"
	assert settings.central_url is None


@pytest.mark.parametrize(
	"conf",
	[
		{
			"mcp_gateway_app_origins": {"crm": "https://crm.mcp.frappe.cloud"},
			"mcp_gateway_openai_challenges": {"crm": "t1"},
		},
		{
			"mcp_gateway_app_origins": "crm=https://crm.mcp.frappe.cloud",
			"mcp_gateway_openai_challenges": "crm=t1",
		},
	],
)
def test_per_app_hosts_and_tokens_come_from_site_config(conf):
	settings = settings_from_site_config(
		{"mcp_gateway_keys": f"k1:{KEY}", **conf}, "https://mcp.bom.frappe.cloud"
	)
	assert settings.app_origins == {"crm": "https://crm.mcp.frappe.cloud"}
	assert settings.openai_challenges == {"crm": "t1"}


def test_an_app_host_must_be_https():
	with pytest.raises(ValueError):
		settings_from_site_config(
			{"mcp_gateway_keys": f"k1:{KEY}", "mcp_gateway_app_origins": {"crm": "http://crm.example.com"}},
			"https://mcp.bom.frappe.cloud",
		)
