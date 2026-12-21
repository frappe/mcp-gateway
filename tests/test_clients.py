import pytest

from mcp_gateway.clients import InvalidClient, parse_document


@pytest.mark.parametrize("uri", ["http://localhost:8080/callback", "https://unrelated.example/callback"])
def test_metadata_cannot_supply_an_unapproved_callback(uri):
	url = "https://claude.ai/client.json"
	with pytest.raises(InvalidClient):
		parse_document(url, {"client_id": url, "redirect_uris": [uri]})


def test_client_metadata_cannot_register_the_other_providers_callback():
	url = "https://chatgpt.com/oauth/client.json"
	with pytest.raises(InvalidClient):
		parse_document(url, {"client_id": url, "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"]})


@pytest.mark.parametrize(
	"uri",
	[
		"https://chatgpt.com/connector_platform_oauth_redirect",
		"https://chatgpt.com/connector/oauth/callback-123_abc",
		"https://platform.openai.com/apps-manage/oauth",
		"https://claude.ai/api/mcp/auth_callback",
	],
)
def test_published_callbacks_are_accepted_for_their_provider(uri):
	host = "claude.ai" if uri.startswith("https://claude.ai/") else "chatgpt.com"
	url = f"https://{host}/oauth/client.json"
	client = parse_document(url, {"client_id": url, "redirect_uris": [uri]})
	assert client.allows(uri)
	assert not client.allows(uri + "/other")
