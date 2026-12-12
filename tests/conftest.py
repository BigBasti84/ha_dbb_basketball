"""Load the HA-free logic module and the recorded DBB fixtures.

The component folder is not imported as a package (its __init__.py needs Home
Assistant); logic.py is loaded on its own as ``dbb_logic``.
"""

import datetime as dt
import importlib.util
import json
import pathlib
import sys
import zoneinfo

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"

_spec = importlib.util.spec_from_file_location(
    "dbb_logic", ROOT / "custom_components" / "dbb_basketball" / "logic.py"
)
logic = importlib.util.module_from_spec(_spec)
sys.modules["dbb_logic"] = logic
_spec.loader.exec_module(logic)

TZ = zoneinfo.ZoneInfo("Europe/Berlin")
# Fixtures were recorded on Saturday 2026-12-12 around 22:40 local time.
RECORDED = dt.datetime(2026, 12, 12, 22, 40, tzinfo=TZ)

U12_LIGA, U12_TEAM = 53840, 313156  # Slama Jama Gröbenzell 2
U10_LIGA, U10_TEAM = 53867, 165476  # Slama Jama Gröbenzell


def load(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))["data"]


@pytest.fixture
def u12_matches():
    return logic.normalize_matches(load(f"spielplan_{U12_LIGA}")["matches"])


@pytest.fixture
def u10_matches():
    return logic.normalize_matches(load(f"spielplan_{U10_LIGA}")["matches"])
