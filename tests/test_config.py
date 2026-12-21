import base64

import pytest

from mcp_gateway.config import load_settings


def key(byte: bytes) -> str:
	return base64.urlsafe_b64encode(byte * 32).decode().rstrip("=")


def test_plain_http_only_for_local_dev_sites():
	keys = f"k1:{key(b'a')}"
	assert load_settings({"GATEWAY_ISSUER": "http://mcpgw.localhost:8002", "GATEWAY_KEYS": keys}).issuer
	with pytest.raises(ValueError):
		load_settings({"GATEWAY_ISSUER": "http://localhost.example.com", "GATEWAY_KEYS": keys})


def test_newest_key_comes_first():
	settings = load_settings(
		{"GATEWAY_ISSUER": "https://gateway.example.com/", "GATEWAY_KEYS": f"k2:{key(b'b')},k1:{key(b'a')}"}
	)
	assert settings.issuer == "https://gateway.example.com"
	assert settings.current_key == "k2"
	assert settings.keys["k1"] == b"a" * 32


@pytest.mark.parametrize(
	"env",
	[
		{"GATEWAY_ISSUER": "http://gateway.example.com", "GATEWAY_KEYS": f"k1:{key(b'a')}"},
		{"GATEWAY_ISSUER": "https://gateway.example.com", "GATEWAY_KEYS": ""},
		{"GATEWAY_ISSUER": "https://gateway.example.com", "GATEWAY_KEYS": "k1:c2hvcnQ"},
	],
)
def test_bad_settings_are_refused(env):
	with pytest.raises(ValueError):
		load_settings(env)


@pytest.mark.parametrize(
	"extra",
	[
		{"GATEWAY_CENTRAL_URL": "http://cloud.example.com"},
		{"GATEWAY_CENTRAL_URL": "https://cloud.example.com/dashboard"},
		{"GATEWAY_CENTRAL_URL": "https://user@cloud.example.com"},
		{"GATEWAY_CENTRAL_SECRET": "too-short"},
	],
	ids=["http", "path", "userinfo", "short secret"],
)
def test_bad_frappe_cloud_settings_are_refused(extra):
	with pytest.raises(ValueError):
		load_settings(
			{"GATEWAY_ISSUER": "https://gateway.example.com", "GATEWAY_KEYS": f"k1:{key(b'a')}"} | extra
		)


def test_frappe_cloud_needs_its_secret_off_local_dev():
	keys = f"k1:{key(b'a')}"
	central = {"GATEWAY_CENTRAL_URL": "https://cloud.example.com"}
	live = {"GATEWAY_ISSUER": "https://gateway.example.com", "GATEWAY_KEYS": keys} | central
	assert not load_settings(live).central_ready
	assert load_settings(live | {"GATEWAY_CENTRAL_SECRET": "s" * 32}).central_ready
	assert load_settings(
		{"GATEWAY_ISSUER": "http://mcpgw.localhost:8002", "GATEWAY_KEYS": keys} | central
	).central_ready


@pytest.mark.parametrize(
	"issuer", ["", "  ", "https://", "https://host:0", "https://host:65536", "https://@host", "https://a.b?"]
)
def test_missing_or_invalid_issuer_is_refused(issuer):
	with pytest.raises(ValueError):
		load_settings({"GATEWAY_ISSUER": issuer, "GATEWAY_KEYS": f"k1:{key(b'a')}"})


def test_mixed_case_https_needs_secure_cookies_and_signatures():
	settings = load_settings(
		{
			"GATEWAY_ISSUER": "HTTPS://Gateway.Example.com:443/",
			"GATEWAY_KEYS": f"k1:{key(b'a')}",
			"GATEWAY_CENTRAL_URL": "https://cloud.example.com",
		}
	)
	assert settings.issuer == "https://gateway.example.com"
	assert settings.is_secure and not settings.central_ready


def test_repeated_app_hosts_are_refused():
	with pytest.raises(ValueError):
		load_settings(
			{
				"GATEWAY_ISSUER": "https://example.com",
				"GATEWAY_KEYS": f"k1:{key(b'a')}",
				"GATEWAY_APP_ORIGINS": "crm=https://app.example.com,lms=https://APP.example.com",
			}
		)
