import base64
import binascii
import json
import math

import httpx
from jsonschema import Draft202012Validator
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from mcp_gateway import __version__, write_policy
from mcp_gateway.apps import App
from mcp_gateway.limits import LimitExceeded
from mcp_gateway.responses import clean
from mcp_gateway.sites import MCP_PATH, InvalidSite, post_to_site
from mcp_gateway.tools import Tool

LATEST_VERSION = "2026-07-28"
LEGACY_VERSION = "2025-11-25"
SUPPORTED_VERSIONS = (LATEST_VERSION, LEGACY_VERSION)
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
META_SERVER = "io.modelcontextprotocol/serverInfo"
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
HEADER_MISMATCH = -32020
UNSUPPORTED_VERSION = -32022
CACHE = {"ttlMs": 3600000, "cacheScope": "private"}
SITE_TOOL_TIMEOUT = 30
SITE_UNREACHABLE = "The site did not confirm the result. Check for saved changes before retrying."
MCP_OFF = (
	"AI access is turned off on your site. A System Manager can turn it on in System Settings, AI Agents."
)


class McpError(Exception):
	def __init__(self, code: int, message: str, status: int = 400, data: dict | None = None):
		super().__init__(message)
		self.code = code
		self.status = status
		self.data = data


class SiteRejectedToken(Exception):
	"""The site no longer accepts the token, so the AI app must refresh or sign in again."""


async def handle(request: Request, app: App, claims: dict) -> Response:
	"""One JSON-RPC request or notification, answered in the protocol version it came in."""
	version, request_id = LEGACY_VERSION, None
	try:
		payload = parse_body(await request.body())
		request_id, params = payload.get("id"), payload.get("params", {})
		version = request_version(request, params)
		if version == LATEST_VERSION:
			check_headers(request, payload, params)
		if "id" not in payload:
			return Response(status_code=202)
		result = await dispatch(request, app, claims, payload["method"], params, version)
	except McpError as error:
		return JSONResponse(error_envelope(request_id, error, version), error.status)
	return JSONResponse(result_envelope(request_id, result, version, app))


def checked_json(data: bytes):
	"""Reject deeply nested data, invalid Unicode and non-finite numbers before forwarding."""
	value = json.loads(data)
	check_value(value, 0)
	return value


def check_value(value, depth):
	if depth > 32:
		raise ValueError("Too many nested objects")
	if isinstance(value, dict):
		for key, item in value.items():
			key.encode()
			check_value(item, depth + 1)
	elif isinstance(value, list):
		for item in value:
			check_value(item, depth + 1)
	elif isinstance(value, str):
		value.encode()
	elif isinstance(value, float) and not math.isfinite(value):
		raise ValueError("Invalid number")


def parse_body(body: bytes) -> dict:
	try:
		payload = checked_json(body)
	except ValueError, UnicodeDecodeError, RecursionError:
		raise McpError(PARSE_ERROR, "Body is not valid JSON") from None
	if (
		not isinstance(payload, dict)
		or payload.get("jsonrpc") != "2.0"
		or not isinstance(payload.get("method"), str)
		or not isinstance(payload.get("params", {}), dict)
		or "result" in payload
		or "error" in payload
	):
		raise McpError(INVALID_REQUEST, "Body must be one JSON-RPC request or notification")
	if "id" in payload and type(payload["id"]) not in (str, int):
		raise McpError(INVALID_REQUEST, "Request id must be a string or integer")
	return payload


def request_version(request: Request, params: dict) -> str:
	version = request.headers.get("MCP-Protocol-Version")
	meta = params.get("_meta", {})
	if not version:
		if isinstance(meta, dict) and meta.get(META_VERSION) == LATEST_VERSION:
			raise McpError(HEADER_MISMATCH, "MCP-Protocol-Version header is required")
		return LEGACY_VERSION
	if version not in SUPPORTED_VERSIONS:
		data = {"supported": list(SUPPORTED_VERSIONS), "requested": version}
		raise McpError(UNSUPPORTED_VERSION, "Unsupported MCP protocol version", data=data)
	return version


def check_headers(request: Request, payload: dict, params: dict) -> None:
	meta = params.get("_meta")
	if not isinstance(meta, dict) or request.headers["MCP-Protocol-Version"] != meta.get(META_VERSION):
		raise McpError(HEADER_MISMATCH, "Protocol version header must match request metadata")
	if not isinstance(meta.get(META_CAPABILITIES), dict):
		raise McpError(INVALID_PARAMS, "Client capabilities must be provided as an object")
	if request.headers.get("Mcp-Method") != payload["method"]:
		raise McpError(HEADER_MISMATCH, "Mcp-Method header must match method")
	if payload["method"] == "tools/call" and decode_name(request.headers.get("Mcp-Name")) != params.get(
		"name"
	):
		raise McpError(HEADER_MISMATCH, "Mcp-Name header must match the tool name")


def decode_name(value: str | None) -> str | None:
	if value and value.startswith("=?base64?") and value.endswith("?="):
		try:
			return base64.b64decode(value[9:-2], validate=True).decode()
		except binascii.Error, UnicodeDecodeError:
			raise McpError(HEADER_MISMATCH, "Mcp-Name header is not valid base64") from None
	return value


async def dispatch(request: Request, app: App, claims: dict, method: str, params: dict, version: str) -> dict:
	if method == "initialize" and version == LEGACY_VERSION:
		return initialize(app, params)
	if method == "ping":
		return {}
	if method == "server/discover" and version == LATEST_VERSION:
		discovery = {"supportedVersions": list(SUPPORTED_VERSIONS), "capabilities": {"tools": {}}}
		return discovery | server_configuration(app) | CACHE
	if method == "tools/list":
		return {"tools": [tool.definition(app.scope) for tool in app.tools]} | CACHE
	if method == "tools/call":
		return await call_tool(request, app, claims, params)
	raise McpError(METHOD_NOT_FOUND, f"Unknown MCP method: {method}", 404)


def initialize(app: App, params: dict) -> dict:
	client = params.get("clientInfo")
	valid_client = isinstance(client, dict) and all(
		isinstance(client.get(key), str) for key in ("name", "version")
	)
	if not isinstance(params.get("protocolVersion"), str) or not isinstance(params.get("capabilities"), dict):
		valid_client = False
	if not valid_client:
		raise McpError(INVALID_PARAMS, "initialize requires protocolVersion, capabilities and clientInfo")
	capabilities = {"tools": {"listChanged": False}}
	return {"protocolVersion": LEGACY_VERSION, "capabilities": capabilities} | server_configuration(app)


def server_configuration(app: App) -> dict:
	server = {"name": app.name, "version": __version__}
	return {"serverInfo": server, "instructions": app.instructions}


async def call_tool(request: Request, app: App, claims: dict, params: dict) -> dict:
	"""Check the tool and its arguments here, so a call outside the app's tools never reaches the site."""
	name = params.get("name")
	tool = app.tool(name) if isinstance(name, str) else None
	if not tool:
		raise McpError(METHOD_NOT_FOUND, f"Unknown tool: {name}", 404)
	arguments = params.get("arguments", {})
	if problems := argument_problems(tool, arguments):
		return error_result(f"Invalid tool arguments: {problems}")
	if tool.write_fields:
		if problem := await check_write(request, claims, tool, arguments):
			return problem
	site_tool, site_arguments = tool.to_site(arguments)
	result = await forward(request, claims, site_tool, site_arguments)
	if not tool.from_site or result["isError"]:
		return result
	try:
		return success_result(tool.from_site(result["structuredContent"], claims))
	except ValueError as error:
		return error_result(str(error))


async def check_write(request, claims, tool, arguments):
	doctype, data = arguments["doctype"], arguments["data"]
	create = tool.name == "create_record"
	schema = write_policy.fields_for(tool.write_fields[doctype], create)
	extra = data.keys() - schema["properties"].keys()
	if extra:
		if not write_policy.can_extend(doctype, extra):
			return error_result("This field cannot be changed through the connector.")
		result = await forward(request, claims, "get_doctype_schema", {"doctype": doctype})
		if result["isError"]:
			return result
		write_policy.add_site_fields(schema, result["structuredContent"], create)
	if not Draft202012Validator(schema).is_valid(data):
		return error_result("Check writable fields, linked records and child rows with get_record_fields.")
	return None


def argument_problems(tool: Tool, arguments) -> str:
	if not isinstance(arguments, dict):
		return "arguments must be an object"
	error = next(Draft202012Validator(tool.input_schema()).iter_errors(arguments), None)
	if not error:
		return ""
	field = ".".join(map(str, error.path)) or "arguments"
	return f"{field[:128]} does not match the tool schema ({error.validator})"


async def forward(request: Request, claims: dict, site_tool: str, arguments: dict) -> dict:
	"""Call the site's own MCP server with the site's token, unlocked only for this request."""
	site = claims["site"]
	body = {
		"jsonrpc": "2.0",
		"id": 1,
		"method": "tools/call",
		"params": {"name": site_tool, "arguments": arguments},
	}
	headers = {"Authorization": f"Bearer {claims['st']}", "Accept": "application/json"}
	try:
		response = await post_to_site(
			request.app.state.http,
			site,
			MCP_PATH,
			request.app.state.resolver,
			json=body,
			headers=headers,
			timeout=SITE_TOOL_TIMEOUT,
		)
	except LimitExceeded:
		return error_result(
			"Site response exceeded the limit. Request fewer fields or rows. Check writes before retrying."
		)
	except InvalidSite, httpx.HTTPError:
		return error_result(SITE_UNREACHABLE)
	if response.status_code == 401:
		raise SiteRejectedToken
	return site_result(response)


def site_error(body: dict) -> str:
	"""Translate known Frappe errors without echoing arbitrary site text or credentials."""
	error = body.get("error") or {}
	result = body.get("result") or {}
	content = result.get("content") if isinstance(result, dict) else None
	message = error.get("message") if isinstance(error, dict) else None
	if isinstance(content, list) and content and isinstance(content[0], dict):
		message = content[0].get("text")
	text = str(message).lower()
	if "not permitted" in text or "permission" in text:
		return "Not permitted"
	if "mandatory" in text or "required" in text or "missing value" in text:
		return "A required field is missing. Check get_record_fields for required fields."
	if "duplicate" in text or "already exists" in text:
		return "A record already exists. Search for it before retrying."
	if "invalid" in text or "could not find" in text:
		return "Check field types, available options and linked record IDs before retrying."
	return "The site refused this request. Check your permissions and input."


def site_result(response: httpx.Response) -> dict:
	if not response.is_success:
		return error_result(MCP_OFF if response.status_code == 404 else SITE_UNREACHABLE)
	try:
		body = checked_json(response.content)
	except ValueError, RecursionError:
		return error_result(SITE_UNREACHABLE)
	if not isinstance(body, dict) or body.get("jsonrpc") != "2.0" or body.get("id") != 1:
		return error_result(SITE_UNREACHABLE)
	result = body.get("result")
	if "error" in body or (isinstance(result, dict) and result.get("isError")):
		return error_result(site_error(body))
	if not isinstance(result, dict):
		return error_result(SITE_UNREACHABLE)
	structured = result.get("structuredContent")
	if not isinstance(structured, dict):
		return error_result("The site did not confirm the result. Check your site before retrying.")
	try:
		return success_result(clean(structured))
	except RecursionError, ValueError:
		return error_result("Invalid site result. Check your site before retrying.")


def success_result(structured: dict) -> dict:
	text = json.dumps(structured, ensure_ascii=False, default=str, allow_nan=False)
	if len(text.encode()) > 2 * 1024 * 1024:
		return error_result("Result too large. Request fewer fields or rows. Check writes before retrying.")
	return {"content": [{"type": "text", "text": text}], "structuredContent": structured, "isError": False}


def error_result(message: str) -> dict:
	return {"content": [{"type": "text", "text": message}], "isError": True}


def result_envelope(request_id, result: dict, version: str, app: App) -> dict:
	if version == LATEST_VERSION:
		meta = result.get("_meta", {}) | {META_SERVER: server_configuration(app)["serverInfo"]}
		result = result | {"resultType": "complete", "_meta": meta}
	else:
		result = {key: value for key, value in result.items() if key not in CACHE}
	return {"jsonrpc": "2.0", "id": request_id, "result": result}


def error_envelope(request_id, error: McpError, version: str) -> dict:
	envelope = {"jsonrpc": "2.0", "error": {"code": error.code, "message": str(error)}}
	if request_id is not None or version == LEGACY_VERSION:
		envelope["id"] = request_id
	if error.data is not None:
		envelope["error"]["data"] = error.data
	return envelope
