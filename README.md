# mcp-gateway

One MCP address for ChatGPT and Claude that forwards each user to their own Frappe site. Site credentials are encrypted inside gateway tokens. The gateway records disconnected grants in its own database so all workers reject them.

Each Frappe app is served at its own path, such as `/crm/mcp`, with its own scope and tools.

## Install on a Frappe site

The gateway is a Frappe app (v16), so Frappe Cloud v2 can host it on a site of its own.

```bash
pilot get-app https://github.com/frappe/mcp-gateway
pilot new-site mcp.bom.frappe.cloud --apps mcp_gateway
pilot frappe --site mcp.bom.frappe.cloud set-config mcp_gateway_keys "k1:<32 random bytes, base64url>"
```

How it fits into Frappe:

- A page renderer answers the gateway's paths: `/<app>/mcp`, `/<app>/oauth-protected-resource`, `/authorize`, `/site/callback`, `/connect/return`, `/health`.
- The gateway serves its own discovery document at `/.well-known/oauth-authorization-server`. The app overrides `authorize`, `get_token`, `revoke_token` and `register_client` to run the gateway's.
- Frappe refuses bearer tokens it did not issue, so an auth hook lets them through on `/<app>/mcp`, as a user with no roles. The gateway then checks its own token.
- Install turns on the site's OAuth discovery document and client registration, and adds that user.
- The gateway itself is a Starlette app, run inside Frappe through `a2wsgi`, so it also runs alone for development.

## Security and rollout

- Deploy on a dedicated site. Configure a canonical HTTPS issuer, the HTTPS dashboard URL, and a random signing secret of at least 32 characters matching Central. Assign a distinct hostname to each app. Use separate encryption keys for each environment.
- Run the gateway site migration before switching traffic. It creates the MCP Revoked Grant table. Drain older workers together so every request checks revocation. Keep the same issuer, resource URLs and encryption keys to preserve existing connections.
- Old tokens remain valid until expiry. A successful refresh upgrades the connection automatically. Pre-upgrade access and refresh tokens have separate identifiers, so paired revocation for those tokens still depends on the site. New token families share a single ID across rotations.
- Disconnect stores only a revocation identifier and expiry. Database failures return 503. Retry a 503 to confirm upstream revocation. A tool call already in progress can still finish. Daily cleanup removes revocations after 91 days. Standalone development keeps revocations in process memory, so use an ephemeral key for each run.
- Enforce limits at ingress before Frappe reads request bodies. Allow up to 1 MiB for MCP and 64 KiB for OAuth. Each worker allows 1,200 MCP calls per grant per minute. Registration and authorization each allow 120 requests per peer per minute, and token and revocation each allow 1,200. Use trusted client addresses and shared edge limits. Redact authorization headers, cookies, query strings and bodies from logs.
- Upstream servers must support identity encoding. Limits are 4 MiB per site tool response, 64 KiB per OAuth response and 10,000 bytes per client document. Tool results over 2 MiB of serialized JSON require a narrower query. Check site state before retrying writes.
- Generic create and update tools enforce [record and field policies](mcp_gateway/write_policy.py). For additional ordinary scalar fields, the gateway checks the connected user's site schema and permissions. Configuration records, executable fields, restricted custom fields and replacement of existing child tables remain unavailable. Site permissions and validation still apply. Verify required fields and side effects on staging.
- Before retiring old keys, allow for client registrations as well as refresh tokens. Removing a key invalidates registrations sealed with it. On emergency retirement, have affected clients register and sign in again.

## Run alone

```bash
uv sync
scripts/dev.sh
```

`scripts/dev.sh` serves on `http://localhost:8765` with a throwaway key.

## Settings

On a Frappe site, set these in site config as `mcp_gateway_*` in lower case, such as `mcp_gateway_keys`. The issuer defaults to `host_name`, else the site name over https. Changes apply on the next request, with no restart.

| Variable | Required | Meaning |
| --- | --- | --- |
| `GATEWAY_ISSUER` | Yes | Public origin, such as `https://mcp.bom.frappe.cloud`. https except on localhost. |
| `GATEWAY_KEYS` | Yes | `kid:key,kid:key`, newest first. Each key is 32 random bytes, base64url. Keep the previous key while its tokens are alive. |
| `GATEWAY_CIMD_HOSTS` | No | Hosts allowed to identify a client by metadata document URL. Default `chatgpt.com,claude.ai`. |
| `GATEWAY_CENTRAL_URL` | Yes | Frappe Cloud dashboard https origin, such as `https://dashboard.frappe.io`. "Continue with Frappe Cloud" opens `/dashboard/onboarding/site` to pick or create a site and returns to `/connect/return` with it. `utm_source` is `claude`, `chatgpt` or `mcp`. |
| `GATEWAY_CENTRAL_SECRET` | Yes | At least 32 characters, shared with Frappe Cloud, set there as `connector_secret`. Frappe Cloud signs the site it returns, and the gateway refuses a site whose signature does not match. Without it, sign in is off except on a local `http://*.localhost` gateway. |
| `GATEWAY_OPENAI_CHALLENGE` | No | Token served at `/.well-known/openai-apps-challenge` on any host without its own token |
| `GATEWAY_APP_ORIGINS` | No | `crm=https://crm.mcp.example.com,...`: an app's own host. Its MCP endpoint and resource metadata move there; sign in stays on the issuer. |
| `GATEWAY_OPENAI_CHALLENGES` | No | `crm=<token>,...`: the OpenAI verification token each app's host serves |
| `GATEWAY_DOCS_URL`, `GATEWAY_PRIVACY_URL`, `GATEWAY_TERMS_URL` | No | Links in the protected resource metadata |

## Verify with OpenAI

OpenAI verifies one plugin per host, and each app is its own plugin. Give each app a host of its own, add it as a domain of the gateway site, and set both settings. In site config they can be objects:

```bash
pilot frappe --site mcp.bom.frappe.cloud set-config mcp_gateway_app_origins '{"crm": "https://crm.mcp.bom.frappe.cloud"}' --parse
pilot frappe --site mcp.bom.frappe.cloud set-config mcp_gateway_openai_challenges '{"crm": "<token from the OpenAI portal>"}' --parse
```

On its own host an app also serves at the root, so the plugin's MCP URL is `https://crm.mcp.bom.frappe.cloud/mcp`, with its metadata at `/oauth-protected-resource`. `/crm/mcp` keeps working there. Connections made at the old address must connect again. Frappe answers every `GET /.well-known/...` itself, so the app answers the challenge and the standard metadata paths (`/.well-known/oauth-protected-resource`, also with `/mcp`) from a `before_request` hook, for clients that skip the 401's pointer.

## Sign in

1. ChatGPT or Claude registers (stateless) or sends a metadata document URL, then opens `/authorize`.
2. The person clicks Continue with Frappe Cloud, signs in there and picks their site, and comes back to `/connect/return`.
3. The gateway sends them to the site's own OAuth with the site's `mcp-gateway` client and its own PKCE pair, keeping the request in an encrypted cookie.
4. `/site/callback` checks the state against the cookie and hands the AI app a sealed code.
5. `/token` checks the AI app's PKCE verifier, swaps the site code at the site, and returns the site's tokens locked inside the gateway's own.

Every site needs a public OAuth client named `mcp-gateway` whose only redirect URI is `<GATEWAY_ISSUER>/site/callback`. It skips the site's own consent screen, since the person already allowed the app on the gateway's page. Until the app creates it, add it from the site's console:

```python
frappe.get_doc(
	doctype="OAuth Client",
	app_name="AI apps",
	redirect_uris="https://<gateway>/site/callback",
	default_redirect_uri="https://<gateway>/site/callback",
	grant_type="Authorization Code",
	response_type="Code",
	token_endpoint_auth_method="None",
	scopes="all",
	skip_authorization=1,
).insert(set_name="mcp-gateway")
```

## Tools

Each app has a fixed list of tools in `tools.py`, each mapped onto a tool of the site's own MCP server (Frappe v16). The gateway answers `initialize`, `server/discover`, `ping` and `tools/list` itself, in both MCP versions Frappe supports, and forwards only `tools/call`. Arguments are checked against the tool's schema first, so a call outside the app's tools never reaches the site. Responses drop internal fields and turn HTML into plain text.

CRM has 10 tools and no delete: list, get and count records, record fields, activity, create and update records, add a comment, convert a lead to a deal, add a contact to a deal.

Every app also has `get_profile`, which tells ChatGPT which user and site a connection acts as.

Helpdesk, at `/helpdesk/mcp`, has 10 tools and no delete: list, get and count records, record fields, a ticket's conversation, create and update records, reply to a ticket, add an internal note, assign a ticket.

Learning, at `/lms/mcp`, has 11 tools and no delete: list, get and count records, record fields, a course's outline and progress, create and update records, add a chapter, enroll learners in a course, add students to a batch.

ERPNext, at `/erpnext/mcp`, has 7 tools and no delete: list, get and count records, record fields, stock balance, create and update records. Records stay drafts: `docstatus` can't be set, so nothing is submitted or cancelled.

Builder, at `/builder/mcp`, has 9 tools and no delete: list, get and count records, record fields, create and update records, snapshot a page, restore a snapshot into the draft, publish a page.

Each app creates the `mcp-gateway` OAuth client on its sites, and answers the connector sign in from Frappe Cloud at its own `return_to_connector` method.

## Test

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```
