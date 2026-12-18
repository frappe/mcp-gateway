import pytest
from starlette.testclient import TestClient

from mcp_gateway.app import create_app
from mcp_gateway.config import Settings

ISSUER = "https://gateway.example.com"
RESOURCE = f"{ISSUER}/crm/mcp"
METADATA = f"{ISSUER}/.well-known/oauth-protected-resource/crm/mcp"


@pytest.fixture
def app():
	return create_app(
		Settings(issuer=ISSUER, keys={"k1": b"k" * 32}, current_key="k1", openai_challenge="abc")
	)


@pytest.fixture
def client(app):
	return TestClient(app, base_url=ISSUER)


def access_token(app, audience=RESOURCE, purpose="access"):
	return app.state.sealer.seal(purpose, {"aud": audience, "app": "crm", "grant": "test"}, ttl=60)


def test_health(client):
	assert client.get("/health").json() == {"status": "ok"}


def test_authorization_server_metadata(client):
	metadata = client.get("/.well-known/oauth-authorization-server").json()
	assert metadata["issuer"] == ISSUER
	assert metadata["code_challenge_methods_supported"] == ["S256"]
	assert metadata["client_id_metadata_document_supported"] is True
	assert "none" in metadata["token_endpoint_auth_methods_supported"]


def test_protected_resource_metadata(client):
	metadata = client.get("/.well-known/oauth-protected-resource/crm/mcp").json()
	assert metadata["resource"] == RESOURCE
	assert metadata["authorization_servers"] == [ISSUER]


def test_protected_resource_metadata_outside_well_known(client):
	assert client.get("/crm/oauth-protected-resource").json()["resource"] == RESOURCE


def test_unknown_app_is_not_found(client):
	assert client.get("/.well-known/oauth-protected-resource/nope/mcp").status_code == 404
	assert client.post("/nope/mcp", json={}).status_code == 404


def test_openai_challenge(client):
	assert client.get("/.well-known/openai-apps-challenge").text == "abc"


def test_mcp_without_token_asks_to_sign_in(client):
	response = client.post("/crm/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
	assert response.status_code == 401
	assert response.headers["www-authenticate"] == f'Bearer resource_metadata="{METADATA}", scope="crm"'


def test_mcp_refuses_tokens_it_did_not_make_for_this_app(app, client):
	for token in (
		"someone-elses-token",
		access_token(app, audience=f"{ISSUER}/helpdesk/mcp"),
		access_token(app, purpose="refresh"),
	):
		response = client.post("/crm/mcp", json={}, headers={"Authorization": f"Bearer {token}"})
		assert response.status_code == 401
		assert 'error="invalid_token"' in response.headers["www-authenticate"]


def test_mcp_accepts_its_own_access_token(app, client):
	ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
	response = client.post("/crm/mcp", json=ping, headers={"Authorization": f"Bearer {access_token(app)}"})
	assert response.json() == {"jsonrpc": "2.0", "id": 1, "result": {}}


def test_mcp_get_and_head(client):
	assert client.get("/crm/mcp").status_code == 405
	assert client.head("/crm/mcp").status_code == 200


def per_app_hosts():
	settings = Settings(
		issuer=ISSUER,
		keys={"k1": b"k" * 32},
		current_key="k1",
		openai_challenge="shared",
		app_origins={"crm": "https://crm.mcp.example.com"},
		openai_challenges={"crm": "crm-token"},
	)
	return create_app(settings)


def test_each_app_host_answers_with_its_own_openai_token():
	app = per_app_hosts()
	assert (
		TestClient(app, base_url="https://crm.mcp.example.com").get("/.well-known/openai-apps-challenge").text
		== "crm-token"
	)
	assert TestClient(app, base_url=ISSUER).get("/.well-known/openai-apps-challenge").text == "shared"


def test_an_app_on_its_own_host_is_its_own_resource_at_the_root():
	app = per_app_hosts()
	crm = TestClient(app, base_url="https://crm.mcp.example.com")
	metadata = crm.get("/oauth-protected-resource").json()
	assert metadata["resource"] == "https://crm.mcp.example.com/mcp"
	assert metadata["authorization_servers"] == [ISSUER]
	assert (
		crm.post("/mcp", json={}, headers={"Authorization": f"Bearer {access_token(app)}"}).status_code == 401
	)
	challenge = crm.post("/mcp", json={}).headers["www-authenticate"]
	assert (
		'resource_metadata="https://crm.mcp.example.com/.well-known/oauth-protected-resource/mcp"'
		in challenge
	)
	token = access_token(app, audience="https://crm.mcp.example.com/mcp")
	ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
	for path in ("/mcp", "/crm/mcp"):
		assert crm.post(path, json=ping, headers={"Authorization": f"Bearer {token}"}).status_code == 200


@pytest.mark.parametrize(
	"path", ["/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"]
)
def test_an_app_host_answers_the_standard_metadata_paths(path):
	crm = TestClient(per_app_hosts(), base_url="https://crm.mcp.example.com")
	metadata = crm.get(path).json()
	assert metadata["resource"] == "https://crm.mcp.example.com/mcp"
	assert metadata["authorization_servers"] == [ISSUER]


def test_the_standard_metadata_paths_need_an_app_host():
	issuer = TestClient(per_app_hosts(), base_url=ISSUER)
	assert issuer.get("/.well-known/oauth-protected-resource").status_code == 404
	assert issuer.get("/.well-known/oauth-protected-resource/mcp").status_code == 404


def test_the_root_mcp_path_needs_an_app_host():
	assert TestClient(per_app_hosts(), base_url=ISSUER).post("/mcp", json={}).status_code == 404


def test_an_app_host_serves_its_icon():
	response = TestClient(per_app_hosts(), base_url="https://crm.mcp.example.com").get("/favicon.ico")
	assert response.status_code == 200
	assert response.headers["content-type"] == "image/png"
	assert response.content.startswith(b"\x89PNG")


def test_the_issuer_host_has_no_app_icon():
	assert TestClient(per_app_hosts(), base_url=ISSUER).get("/favicon.ico").status_code == 404


@pytest.mark.parametrize(
	"origin",
	["https://evil.example.com", "https://chatgpt.com.evil.example.com", "http://chatgpt.com", "null"],
)
def test_mcp_refuses_a_browser_origin_it_does_not_trust(client, origin):
	response = client.post("/crm/mcp", json={}, headers={"Origin": origin})
	assert response.status_code == 403


@pytest.mark.parametrize(
	"origin",
	[ISSUER, "https://chatgpt.com", "https://claude.ai", "http://127.0.0.1:6274", "http://localhost:6274"],
)
def test_mcp_lets_trusted_origins_through_to_sign_in(client, origin):
	assert client.post("/crm/mcp", json={}, headers={"Origin": origin}).status_code == 401


def test_an_app_path_does_not_answer_on_another_apps_host():
	settings = Settings(
		issuer=ISSUER,
		keys={"k1": b"k" * 32},
		current_key="k1",
		app_origins={"crm": "https://crm.mcp.example.com", "helpdesk": "https://helpdesk.mcp.example.com"},
	)
	crm = TestClient(create_app(settings), base_url="https://crm.mcp.example.com")
	assert crm.post("/helpdesk/mcp", json={}).status_code == 404
	assert crm.post("/crm/mcp", json={}).status_code == 401
	assert (
		TestClient(create_app(settings), base_url="https://other.example.com").post("/crm/mcp").status_code
		== 404
	)
