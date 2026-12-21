"""Runtime configuration: dataclass + environment overrides, no third-party deps."""
from __future__ import annotations

import os
from dataclasses import dataclass

from .errors import ValidationError

ENV_PREFIX = "EVAL_OBS_"


@dataclass(frozen=True)
class Settings:
    """All tunables in one place. ``db_path=None`` means in-memory storage."""

    db_path: str | None = None
    default_threshold: float = 0.5
    latency_budget_ms: float = 2_000.0
    cost_budget_usd: float = 0.05
    max_text_chars: int = 100_000
    log_level: str = "INFO"
    log_json: bool = False

    def __post_init__(self) -> None:
        if not 0.0 <= self.default_threshold <= 1.0:
            raise ValidationError("default_threshold must be within [0, 1]")
        if self.latency_budget_ms <= 0 or self.cost_budget_usd < 0:
            raise ValidationError("latency/cost budgets must be positive")
        if self.max_text_chars <= 0:
            raise ValidationError("max_text_chars must be positive")
        if self.log_level.upper() not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValidationError(f"unknown log_level: {self.log_level!r}")

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        """Build settings from ``EVAL_OBS_*`` variables, falling back to defaults."""
        env = os.environ if env is None else env

        def get(name: str) -> str | None:
            return env.get(ENV_PREFIX + name)

        kwargs: dict = {}
        if get("DB_PATH"):
            kwargs["db_path"] = get("DB_PATH")
        for name, field, cast in (
            ("DEFAULT_THRESHOLD", "default_threshold", float),
            ("LATENCY_BUDGET_MS", "latency_budget_ms", float),
            ("COST_BUDGET_USD", "cost_budget_usd", float),
            ("MAX_TEXT_CHARS", "max_text_chars", int),
        ):
            raw = get(name)
            if raw is not None:
                try:
                    kwargs[field] = cast(raw)
                except ValueError as exc:
                    raise ValidationError(f"{ENV_PREFIX}{name}={raw!r} is not a number") from exc
        if get("LOG_LEVEL"):
            kwargs["log_level"] = get("LOG_LEVEL").upper()
        if get("LOG_JSON") is not None:
            kwargs["log_json"] = get("LOG_JSON").strip().lower() in {"1", "true", "yes"}
        return cls(**kwargs)
