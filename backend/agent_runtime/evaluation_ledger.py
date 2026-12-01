"""An evaluation reserves before sending and retains its allowance across restarts."""
from platform_compat import fcntl
import durable
import json
import os
from pathlib import Path
import tempfile
import secrets
import math

from agent_runtime.evaluation_budget import EvaluationBudget, EvaluationLimit


class LedgerBudget(EvaluationBudget):
    def __init__(self, path, *, model, **kwargs):
        super().__init__(**kwargs)
        self.path, self.model = Path(path), model
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def reserve(self, input_tokens, output_tokens):
        lock = self.path.with_suffix(self.path.suffix + ".lock")
        descriptor = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            identity = {"model": self.model, "max_usd": self.max_usd,
                        "input_ceiling_per_million": self.input_ceiling_per_million,
                        "output_ceiling_per_million": self.output_ceiling_per_million}
            if self.path.exists():
                try:
                    stored = json.loads(self.path.read_text())
                    if stored["authorization"] != identity:
                        raise EvaluationLimit("Budget ledger belongs to a different authorization; no model request sent")
                    self.reserved_usd, self.calls = stored["reserved_usd"], stored["calls"]
                    if type(self.reserved_usd) not in (int, float) or not 0 <= self.reserved_usd <= self.max_usd or type(self.calls) is not int or self.calls < 0:
                        raise ValueError("invalid stored reservation")
                except (ValueError, KeyError, TypeError, OSError) as error:
                    raise EvaluationLimit("Budget ledger is unreadable; no model request sent") from error
            before = self.reserved_usd
            super().reserve(input_tokens, output_tokens)
            reservation = secrets.token_hex(16)
            pending = stored.get("pending", {}) if self.path.exists() else {}
            pending[reservation] = {"usd": self.reserved_usd - before, "input_tokens": input_tokens, "output_tokens": output_tokens}
            fd, temporary = tempfile.mkstemp(prefix="evaluation-reservation-", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w") as output:
                    json.dump({"version": 2, "authorization": identity, "reserved_usd": self.reserved_usd, "calls": self.calls,
                               "pending": pending, "settled_calls": stored.get("settled_calls", 0) if self.path.exists() else 0}, output)
                    output.flush(); os.fsync(output.fileno())
                durable.replace(temporary, self.path)
            finally:
                Path(temporary).unlink(missing_ok=True)
            return reservation

    def settle(self, reservation, usage):
        """Replace one allowance with conservative reported cost, atomically.

        Existing version-1 allowances are never refunded. This method accepts
        only uncached complete token usage, including Cerebras reasoning tokens;
        absent, invalid, over-limit and failed responses retain their reservation.
        """
        for key in ("input_tokens", "output_tokens"):
            if type(usage.get(key)) is not int or usage[key] <= 0:
                return
        if any(usage.get(k, 0) != 0 for k in ("cache_creation_input_tokens", "cache_read_input_tokens")):
            return
        descriptor = os.open(self.path.with_suffix(self.path.suffix + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            stored = json.loads(self.path.read_text())
            identity = {"model": self.model, "max_usd": self.max_usd,
                        "input_ceiling_per_million": self.input_ceiling_per_million,
                        "output_ceiling_per_million": self.output_ceiling_per_million}
            if stored["authorization"] != identity or self.model != "gpt-oss-120b":
                raise EvaluationLimit("Cannot settle a different provider/budget authorization")
            pending = stored.get("pending", {})
            held = pending.get(reservation)
            if held is None:
                return  # Re-reading a final message cannot refund twice.
            if usage["input_tokens"] > held["input_tokens"] or usage["output_tokens"] > held["output_tokens"]:
                raise EvaluationLimit("Provider usage exceeded its pre-call token reservation; stop evaluation")
            settled = ((math.ceil(usage["input_tokens"] * 1.1) + 128) * self.input_ceiling_per_million
                       + usage["output_tokens"] * self.output_ceiling_per_million) / 1000000
            stored["reserved_usd"] = stored["reserved_usd"] - held["usd"] + settled
            if not 0 <= stored["reserved_usd"] <= self.max_usd or settled > held["usd"]:
                raise EvaluationLimit("Invalid evaluation settlement; stop evaluation")
            del pending[reservation]
            stored["settled_calls"] = stored.get("settled_calls", 0) + 1
            fd, temporary = tempfile.mkstemp(prefix="evaluation-settlement-", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w") as output:
                    json.dump(stored, output)
                    output.flush(); os.fsync(output.fileno())
                durable.replace(temporary, self.path)
            finally:
                Path(temporary).unlink(missing_ok=True)
            self.reserved_usd, self.calls = stored["reserved_usd"], stored["calls"]
