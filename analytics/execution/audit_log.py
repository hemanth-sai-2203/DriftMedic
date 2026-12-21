"""Stage 16.1: Hash-chained and HMAC-SHA256-authenticated append-only audit log.

Explicit security disclosures:
- SHA-256 event hash chain + monotonic `seq` detects edits, deletion, and reordering.
- HMAC-SHA256 signature with a protected secret key provides authenticated tamper
  detection under that shared server key. It does NOT provide individual-user
  non-repudiation (asymmetric per-user signing is required for non-repudiation).
- A local JSONL file is NOT immutable remote storage; production requires a WORM
  or remote append-only audit sink.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class AuditIntegrityError(RuntimeError):
    """Raised when audit log hash-chain or HMAC verification fails."""


def _canonical_json(obj: dict[str, Any]) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class SignedAuditLog:
    """Append-only JSONL audit ledger with SHA-256 chaining + HMAC-SHA256 signatures."""

    GENESIS_HASH = "0" * 64

    def __init__(
        self,
        path: Path,
        *,
        hmac_key: bytes,
        key_id: str = "local-hmac-v1",
        verification_keyring: dict[str, bytes] | None = None,
    ) -> None:
        if not hmac_key or len(hmac_key) < 16:
            raise ValueError("hmac_key must be at least 16 bytes for authenticated audit signing.")
        if not key_id or not key_id.strip():
            raise ValueError("key_id must be a non-empty public identifier.")
        self.path = Path(path)
        self.key_id = key_id.strip()
        self._hmac_key = hmac_key
        self._keyring: dict[str, bytes] = dict(verification_keyring or {})
        self._keyring.setdefault(self.key_id, self._hmac_key)

    def _last_state(self) -> tuple[int, str]:
        if not self.path.is_file():
            return 0, self.GENESIS_HASH
        lines = [ln for ln in self.path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if not lines:
            return 0, self.GENESIS_HASH
        last = json.loads(lines[-1])
        return int(last.get("seq", len(lines))), str(last["event_sha256"])

    def _sign(self, payload_bytes: bytes, *, key: bytes | None = None) -> str:
        return hmac.new(key or self._hmac_key, payload_bytes, hashlib.sha256).hexdigest()

    def append(
        self,
        *,
        event_type: str,
        actor_sub: str,
        details: dict[str, Any],
        timestamp_utc: str | None = None,
    ) -> dict[str, Any]:
        last_seq, prev_hash = self._last_state()
        body = {
            "seq": last_seq + 1,
            "key_id": self.key_id,
            "event_type": event_type,
            "actor_sub": actor_sub,
            "timestamp_utc": timestamp_utc or _utc_now(),
            "prev_event_sha256": prev_hash,
            "details": details,
        }
        canonical = _canonical_json(body)
        event_sha256 = hashlib.sha256(canonical).hexdigest()
        hmac_sig = self._sign(canonical)

        record = {
            **body,
            "event_sha256": event_sha256,
            "hmac_sha256": hmac_sig,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")
        return record

    def verify_all(self) -> int:
        """Verify monotonic seq, SHA-256 chain continuity, key_id, and HMAC-SHA256 signatures."""
        if not self.path.is_file():
            return 0
        expected_prev = self.GENESIS_HASH
        expected_seq = 1
        count = 0
        for line_no, raw_line in enumerate(
            self.path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if not raw_line.strip():
                continue
            try:
                rec = json.loads(raw_line)
            except json.JSONDecodeError as exc:
                raise AuditIntegrityError(f"Malformed JSON on audit line {line_no}: {exc}") from exc

            if rec.get("seq") != expected_seq:
                raise AuditIntegrityError(
                    f"Sequence mismatch on audit line {line_no}: expected seq={expected_seq}, "
                    f"found={rec.get('seq')}."
                )
            if rec.get("prev_event_sha256") != expected_prev:
                raise AuditIntegrityError(
                    f"Hash-chain break on audit line {line_no}: expected prev={expected_prev}, "
                    f"found={rec.get('prev_event_sha256')}."
                )
            rec_key_id = str(rec.get("key_id", ""))
            verify_key = self._keyring.get(rec_key_id)
            if verify_key is None:
                raise AuditIntegrityError(
                    f"Unknown audit signing key_id '{rec_key_id}' on line {line_no}."
                )
            body = {
                "seq": rec["seq"],
                "key_id": rec_key_id,
                "event_type": rec["event_type"],
                "actor_sub": rec["actor_sub"],
                "timestamp_utc": rec["timestamp_utc"],
                "prev_event_sha256": rec["prev_event_sha256"],
                "details": rec["details"],
            }
            canonical = _canonical_json(body)
            actual_sha = hashlib.sha256(canonical).hexdigest()
            if actual_sha != rec.get("event_sha256"):
                raise AuditIntegrityError(f"event_sha256 mismatch on audit line {line_no}.")

            expected_sig = self._sign(canonical, key=verify_key)
            if not hmac.compare_digest(expected_sig, str(rec.get("hmac_sha256", ""))):
                raise AuditIntegrityError(
                    f"HMAC signature verification failed on audit line {line_no}."
                )
            expected_prev = actual_sha
            expected_seq += 1
            count += 1
        return count
