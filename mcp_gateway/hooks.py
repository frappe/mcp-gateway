app_name = "mcp_gateway"
app_title = "MCP Gateway"
app_publisher = "Frappe Technologies Pvt. Ltd."
app_description = "One MCP address for ChatGPT and Claude that forwards each user to their own Frappe site"
app_email = "developers@frappe.io"
app_license = "agpl-3.0"

after_install = "mcp_gateway.frappe_bridge.after_install"
after_migrate = "mcp_gateway.frappe_bridge.after_install"

page_renderer = ["mcp_gateway.frappe_bridge.GatewayPage"]

auth_hooks = ["mcp_gateway.frappe_bridge.allow_gateway_tokens"]

before_request = ["mcp_gateway.frappe_bridge.serve_well_known"]

# The site's OAuth discovery document names these endpoints; the gateway answers them.
override_whitelisted_methods = {
	"frappe.integrations.oauth2.authorize": "mcp_gateway.frappe_bridge.authorize",
	"frappe.integrations.oauth2.get_token": "mcp_gateway.frappe_bridge.get_token",
	"frappe.integrations.oauth2.revoke_token": "mcp_gateway.frappe_bridge.revoke_token",
	"frappe.integrations.oauth2.register_client": "mcp_gateway.frappe_bridge.register_client",
}

scheduler_events = {"daily": ["mcp_gateway.grants.prune_revocations"]}
