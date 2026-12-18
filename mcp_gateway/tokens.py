import json
import time
from collections.abc import Callable

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from joserfc import jwe
from joserfc.errors import JoseError
from joserfc.jwk import OctKey

ALGORITHMS = ["dir", "A256GCM"]


class InvalidToken(Exception):
	pass


class Sealer:
	"""Locks claims into a JWE only this gateway can open. Each purpose has its own key,
	so a token made for one purpose never opens as another."""

	def __init__(self, keys: dict[str, bytes], current_key: str, now: Callable[[], float] = time.time):
		self.keys = keys
		self.current_key = current_key
		self.now = now

	def seal(self, purpose: str, claims: dict, ttl: int) -> str:
		issued = int(self.now())
		payload = {**claims, "typ": purpose, "iat": issued, "exp": issued + ttl}
		header = {"alg": "dir", "enc": "A256GCM", "kid": self.current_key}
		return jwe.encrypt_compact(header, json.dumps(payload), self.key(self.current_key, purpose))

	def open(self, purpose: str, token: str) -> dict:
		try:
			opened = jwe.decrypt_compact(token, lambda guest: self.guest_key(guest, purpose), ALGORITHMS)
			claims = json.loads(opened.plaintext)
		except (JoseError, ValueError, KeyError, TypeError, RecursionError) as error:
			raise InvalidToken from error
		if claims.get("typ") != purpose or claims.get("exp", 0) <= self.now():
			raise InvalidToken
		return claims

	def guest_key(self, guest, purpose: str) -> OctKey:
		return self.key(guest.headers()["kid"], purpose)

	def key(self, kid: str, purpose: str) -> OctKey:
		derived = HKDF(
			algorithm=hashes.SHA256(), length=32, salt=None, info=f"mcp-gateway/{purpose}".encode()
		)
		return OctKey.import_key(derived.derive(self.keys[kid]))
