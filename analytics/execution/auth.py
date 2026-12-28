"""Stage 16.1: Provider-agnostic OIDC JWT verification and authenticated SoD.

Standalone module (FastAPI integration deferred). Uses RS256 JWKS verification
via `cryptography` (no network calls required when JWKS is supplied directly).
Never trusts client- or CLI-supplied role strings.
"""

from __future__ import annotations

import base64
import json
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa


class AuthError(RuntimeError):
    """Raised on invalid JWT signature, claims, expiry, role, or SoD failure."""


@dataclass(frozen=True)
class OIDCConfig:
    issuer: str
    audience: str
    roles_claim: str = "roles"
    clock_skew_seconds: int = 30

    def __post_init__(self) -> None:
        if not self.issuer or not self.issuer.strip():
            raise AuthError("OIDCConfig.issuer must be non-empty.")
        if not self.audience or not self.audience.strip():
            raise AuthError("OIDCConfig.audience must be non-empty.")
        if not (0 <= self.clock_skew_seconds <= 300):
            raise AuthError("OIDCConfig.clock_skew_seconds must be between 0 and 300.")


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    subject: str
    issuer: str
    audience: str
    roles: frozenset[str]
    expires_at_epoch: int
    token_id: str | None = None

    @property
    def identity_key(self) -> str:
        """Canonical identity bound to both issuer and subject."""
        return f"{self.issuer}|{self.subject}"


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def _b64url_to_int(segment: str) -> int:
    return int.from_bytes(_b64url_decode(segment), byteorder="big")


def rsa_public_key_to_jwk(public_key: rsa.RSAPublicKey, *, kid: str) -> dict[str, Any]:
    """Serialize an RSA public key into a minimal JWKS key dict (used in tests/setup)."""
    numbers = public_key.public_numbers()

    def _enc(val: int) -> str:
        length = (val.bit_length() + 7) // 8
        return base64.urlsafe_b64encode(val.to_bytes(length, "big")).rstrip(b"=").decode("ascii")

    return {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": kid,
        "n": _enc(numbers.n),
        "e": _enc(numbers.e),
    }


def _jwk_to_rsa_public_key(jwk: dict[str, Any]) -> rsa.RSAPublicKey:
    if jwk.get("kty") != "RSA":
        raise AuthError(f"Unsupported JWK key type '{jwk.get('kty')}'; expected 'RSA'.")
    use = jwk.get("use")
    if use is not None and use != "sig":
        raise AuthError(f"Unsupported JWK key usage '{use}'; expected 'sig'.")
    alg = jwk.get("alg")
    if alg is not None and alg != "RS256":
        raise AuthError(f"Unsupported JWK algorithm '{alg}'; expected 'RS256'.")
    pub_numbers = rsa.RSAPublicNumbers(
        e=_b64url_to_int(jwk["e"]),
        n=_b64url_to_int(jwk["n"]),
    )
    return pub_numbers.public_key()


def sign_test_rs256_jwt(
    *,
    private_key: rsa.RSAPrivateKey,
    kid: str,
    claims: dict[str, Any],
) -> str:
    """Create a signed RS256 JWT strictly for offline unit tests."""
    header = {"alg": "RS256", "typ": "JWT", "kid": kid}

    def _b64(obj: dict[str, Any]) -> str:
        raw = json.dumps(obj, separators=(",", ":"), sort_keys=True).encode("utf-8")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    signing_input = f"{_b64(header)}.{_b64(claims)}"
    sig = private_key.sign(
        signing_input.encode("ascii"),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")
    return f"{signing_input}.{sig_b64}"


class OIDCVerifier:
    """Provider-agnostic RS256 JWT verifier backed by static JWKS or cached JWKS fetcher.

    Supports safe key rotation by refreshing the cached JWKS (bounded by
    `min_refresh_interval_seconds`) when an unknown `kid` is presented.
    """

    def __init__(
        self,
        config: OIDCConfig,
        jwks: dict[str, Any] | None = None,
        *,
        jwks_fetcher: Callable[[], dict[str, Any]] | None = None,
        jwks_cache_ttl_seconds: float = 300.0,
        min_refresh_interval_seconds: float = 10.0,
    ) -> None:
        self.config = config
        self._jwks_fetcher = jwks_fetcher
        self._jwks_cache_ttl_seconds = jwks_cache_ttl_seconds
        self._min_refresh_interval_seconds = min_refresh_interval_seconds
        self._lock = threading.Lock()
        self._keys: dict[str, rsa.RSAPublicKey] = {}
        self._last_fetched_mono: float = 0.0
        if jwks is not None:
            self._load_jwks_locked(jwks)
            self._last_fetched_mono = time.monotonic()

    @classmethod
    def from_jwks_url(
        cls,
        config: OIDCConfig,
        jwks_url: str,
        *,
        timeout_seconds: float = 5.0,
        jwks_cache_ttl_seconds: float = 300.0,
        http_client: httpx.Client | None = None,
    ) -> "OIDCVerifier":
        if not jwks_url or not jwks_url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
            raise AuthError(
                "OIDC JWKS URL must use https:// (or loopback http:// for local testing)."
            )

        def _fetch() -> dict[str, Any]:
            if http_client is not None:
                resp = http_client.get(jwks_url, timeout=timeout_seconds)
            else:
                with httpx.Client(timeout=timeout_seconds) as client:
                    resp = client.get(jwks_url)
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict) or not isinstance(data.get("keys"), list):
                raise AuthError("JWKS endpoint returned malformed document (missing 'keys' list).")
            return data

        return cls(
            config,
            jwks=None,
            jwks_fetcher=_fetch,
            jwks_cache_ttl_seconds=jwks_cache_ttl_seconds,
        )

    def _load_jwks_locked(self, jwks: dict[str, Any]) -> None:
        loaded: dict[str, rsa.RSAPublicKey] = {}
        for jwk in jwks.get("keys", []):
            kid = jwk.get("kid")
            if kid:
                loaded[str(kid)] = _jwk_to_rsa_public_key(jwk)
        self._keys = loaded

    def _resolve_key(self, kid: str) -> rsa.RSAPublicKey | None:
        with self._lock:
            now = time.monotonic()
            needs_ttl_refresh = (
                self._jwks_fetcher is not None
                and (not self._keys or (now - self._last_fetched_mono) >= self._jwks_cache_ttl_seconds)
            )
            if needs_ttl_refresh and self._jwks_fetcher is not None:
                try:
                    self._load_jwks_locked(self._jwks_fetcher())
                    self._last_fetched_mono = now
                except Exception as exc:
                    if not self._keys:
                        raise AuthError(f"Failed to fetch JWKS document: {exc}") from exc

            key = self._keys.get(kid)
            if (
                key is None
                and self._jwks_fetcher is not None
                and (now - self._last_fetched_mono) >= self._min_refresh_interval_seconds
            ):
                # Safe rotation refresh on unknown kid (rate-limited to avoid JWKS DoS).
                try:
                    self._load_jwks_locked(self._jwks_fetcher())
                    self._last_fetched_mono = now
                except Exception as exc:
                    raise AuthError(f"Failed to refresh JWKS on key rotation: {exc}") from exc
                key = self._keys.get(kid)
            return key

    def verify_token(
        self,
        token: str,
        *,
        now_utc: datetime | None = None,
    ) -> AuthenticatedPrincipal:
        parts = token.split(".")
        if len(parts) != 3:
            raise AuthError("Malformed JWT: expected 3 dot-separated segments.")
        header_b64, payload_b64, sig_b64 = parts

        try:
            header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
            claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
            signature = _b64url_decode(sig_b64)
        except Exception as exc:
            raise AuthError(f"Malformed JWT encoding: {exc}") from exc

        if header.get("alg") != "RS256":
            raise AuthError(f"Unsupported JWT algorithm '{header.get('alg')}'; only RS256 allowed.")
        kid = str(header.get("kid", ""))
        key = self._resolve_key(kid)
        if key is None:
            raise AuthError(f"Unknown JWT signing key id '{kid}'.")

        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        try:
            key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())
        except InvalidSignature as exc:
            raise AuthError("Invalid JWT signature.") from exc

        # Issuer & Audience validation
        if claims.get("iss") != self.config.issuer:
            raise AuthError(
                f"Invalid JWT issuer '{claims.get('iss')}'; expected '{self.config.issuer}'."
            )
        aud = claims.get("aud")
        aud_ok = (aud == self.config.audience) or (
            isinstance(aud, list) and self.config.audience in aud
        )
        if not aud_ok:
            raise AuthError(
                f"Invalid JWT audience '{aud}'; expected '{self.config.audience}'."
            )

        # Subject & Expiry validation
        sub = str(claims.get("sub", "")).strip()
        if not sub:
            raise AuthError("JWT missing required 'sub' claim.")
        if "exp" not in claims:
            raise AuthError("JWT missing required 'exp' claim.")
        try:
            exp = int(claims["exp"])
        except (TypeError, ValueError) as exc:
            raise AuthError("JWT 'exp' claim must be an integer epoch timestamp.") from exc

        now_epoch = int((now_utc or datetime.now(timezone.utc)).timestamp())
        if "nbf" in claims:
            try:
                nbf = int(claims["nbf"])
            except (TypeError, ValueError) as exc:
                raise AuthError("JWT 'nbf' claim must be an integer epoch timestamp.") from exc
            if now_epoch + self.config.clock_skew_seconds < nbf:
                raise AuthError("JWT is not yet valid (nbf in future).")
        if now_epoch > exp + self.config.clock_skew_seconds:
            raise AuthError("JWT has expired.")

        raw_roles = claims.get(self.config.roles_claim, [])
        if not isinstance(raw_roles, list) or not all(isinstance(r, str) for r in raw_roles):
            raise AuthError(f"JWT '{self.config.roles_claim}' claim must be a list of strings.")

        return AuthenticatedPrincipal(
            subject=sub,
            issuer=str(claims["iss"]),
            audience=self.config.audience,
            roles=frozenset(r.strip() for r in raw_roles if r.strip()),
            expires_at_epoch=exp,
            token_id=str(claims["jti"]) if "jti" in claims else None,
        )


def authorize_sod(
    *,
    submitter: AuthenticatedPrincipal,
    approver: AuthenticatedPrincipal,
    executor: AuthenticatedPrincipal,
    required_approver_roles: tuple[str, ...] | list[str],
) -> None:
    """Enforce authenticated separation of duties and role authorization."""
    subs = {
        "submitter": submitter.identity_key,
        "approver": approver.identity_key,
        "executor": executor.identity_key,
    }
    if len(set(subs.values())) != 3:
        raise AuthError(
            f"Separation-of-duties violation: submitter, approver, and executor must have "
            f"distinct authenticated (issuer, subject) identities (got {subs})."
        )
    allowed = set(required_approver_roles)
    if not (approver.roles & allowed):
        raise AuthError(
            f"Approver '{approver.subject}' lacks required role(s) {sorted(allowed)} "
            f"(has {sorted(approver.roles)})."
        )
