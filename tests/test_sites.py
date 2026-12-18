import asyncio

import httpx
import pytest

from mcp_gateway.sites import InvalidSite, outbound_client, post_to_site


def run(coroutine):
	return asyncio.run(coroutine)


def test_a_second_dns_answer_cannot_redirect_the_call():
	answers = [["93.184.216.34"], ["10.0.0.5"]]
	seen = []

	async def rebinding(host):
		return answers.pop(0)

	async def post():
		async with httpx.AsyncClient(
			transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200))
		) as http:
			return await post_to_site(http, "acme.frappe.cloud", "/api/v2/mcp", rebinding, json={})

	assert run(post()).status_code == 200
	assert seen[0].url.host == "93.184.216.34"
	assert seen[0].headers["host"] == "acme.frappe.cloud"
	assert seen[0].extensions["sni_hostname"] == "acme.frappe.cloud"
	assert answers == [["10.0.0.5"]]


def test_an_ipv6_address_is_bracketed():
	seen = []

	async def resolver(host):
		return ["2606:4700::6810:84e5"]

	async def post():
		async with httpx.AsyncClient(
			transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200))
		) as http:
			await post_to_site(http, "acme.frappe.cloud", "/x", resolver)

	run(post())
	assert seen[0].url.host == "2606:4700::6810:84e5"


def test_a_private_answer_is_refused_before_any_call():
	async def private(host):
		return ["10.0.0.5"]

	async def post():
		async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: pytest.fail("called"))) as http:
			await post_to_site(http, "acme.frappe.cloud", "/x", private)

	with pytest.raises(InvalidSite):
		run(post())


def test_the_shared_client_keeps_no_cookies():
	seen = []

	def site(request):
		seen.append(request)
		return httpx.Response(200, headers={"Set-Cookie": "sid=attacker; Domain=.frappe.cloud; Path=/"})

	async def calls():
		async with outbound_client(5, httpx.MockTransport(site)) as http:
			await http.post("https://evil.frappe.cloud/api/v2/mcp")
			await http.post("https://acme.frappe.cloud/api/v2/mcp")
			return http

	http = run(calls())
	assert "cookie" not in seen[1].headers
	assert len(http.cookies) == 0


def test_the_shared_client_keeps_no_site_connection_and_ignores_proxy_settings():
	http = outbound_client(5)
	assert http._transport._pool._max_keepalive_connections == 0
	assert not http.trust_env
