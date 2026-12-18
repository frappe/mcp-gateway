"""Record only disconnected grants. A normal connection needs no cache entry."""

import asyncio
import hashlib
import time
from contextvars import Context

DOCTYPE = "MCP Revoked Grant"
RETENTION = 91 * 86400


class GrantStoreUnavailable(Exception):
	pass


def grant_id(claims: dict) -> str:
	"""Carry old refresh tokens into a family without conflating users of one OAuth client."""
	if claims.get("grant"):
		return claims["grant"]
	credential = claims.get("srt") or claims["st"]
	return hashlib.sha256(f"{claims['site']}\0{credential}".encode()).hexdigest()


class LocalGrants:
	"""Single-process development only."""

	def __init__(self):
		self.revoked = {}

	async def valid(self, grant):
		return self.revoked.get(grant, 0) <= time.monotonic()

	async def revoke(self, grant):
		now = time.monotonic()
		self.revoked = {k: v for k, v in self.revoked.items() if v > now}
		self.revoked[grant] = now + RETENTION


class SiteGrants:
	"""Use the gateway site's database, independent of cache eviction or worker restarts."""

	def __init__(self, site):
		self.site = site

	async def valid(self, grant):
		return not await self._query(grant, False)

	async def revoke(self, grant):
		await self._query(grant, True)

	async def _query(self, grant, revoke):
		# Do not share the caller's Frappe connection or transaction across threads.
		try:
			return await asyncio.to_thread(Context().run, self._transaction, grant, revoke)
		except Exception as error:
			raise GrantStoreUnavailable from error

	def _transaction(self, grant, revoke):
		import frappe

		with frappe.init_site(self.site):
			frappe.connect(set_admin_as_user=False)
			if not revoke:
				return frappe.db.exists(DOCTYPE, grant, cache=False)
			frappe.db.bulk_insert(
				DOCTYPE,
				["name", "expires_at"],
				[(grant, int(time.time()) + RETENTION)],
				ignore_duplicates=True,
			)
			frappe.db.commit()


def prune_revocations():
	"""Remove markers only after every associated refresh token has expired."""
	import frappe

	frappe.db.delete(DOCTYPE, {"expires_at": ["<", int(time.time())]})
