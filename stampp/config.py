"""Typed settings, loaded from stampp.toml. Model ID and prices live only there."""

import tomllib
from decimal import Decimal
from pathlib import Path

from pydantic import Field

from stampp.agent.retry import RetryPolicy
from stampp.schemas import Model


class ModelSettings(Model):
    id: str
    max_output_tokens: int
    input_usd_per_mtok: Decimal
    output_usd_per_mtok: Decimal
    cache_read_usd_per_mtok: Decimal
    cache_write_usd_per_mtok: Decimal


class Limits(Model):
    max_steps: int = Field(gt=0)
    max_tool_calls: int = Field(gt=0)
    max_tokens: int = Field(gt=0)
    max_cost_usd: Decimal = Field(gt=0)
    timeout_seconds: float = Field(gt=0)
    request_timeout_seconds: float = Field(gt=0)
    verdict_retries: int = Field(ge=0)


class Tolerances(Model):
    unit_price_percent: Decimal = Field(ge=0)
    quantity: Decimal = Field(ge=0)
    arithmetic_amount: Decimal = Field(ge=0)


class DateRules(Model):
    max_age_days: int = Field(gt=0)


class Settings(Model):
    limits: Limits
    retry: RetryPolicy
    tolerances: Tolerances
    dates: DateRules
    model: ModelSettings | None = None


def load_settings(path: Path) -> Settings:
    # parse_float keeps money and tolerances exact.
    return Settings.model_validate(tomllib.loads(path.read_text(encoding="utf-8"), parse_float=str))
