from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from stampp.config import load_settings

REPO_CONFIG = Path(__file__).parent.parent / "stampp.toml"


def test_the_committed_config_loads() -> None:
    settings = load_settings(REPO_CONFIG)
    assert settings.limits.max_cost_usd == Decimal("0.05")
    assert settings.tolerances.unit_price_percent == Decimal("1")
    assert settings.model is not None and settings.model.id == "claude-haiku-5-5"


def test_a_misspelled_setting_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "stampp.toml"
    path.write_text(REPO_CONFIG.read_text().replace("max_steps", "max_stpes"))
    with pytest.raises(ValidationError):
        load_settings(path)
