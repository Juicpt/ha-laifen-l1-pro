"""Integration identifiers shared by HA platforms."""
from collections.abc import Mapping
from enum import StrEnum
from math import isfinite
from typing import Any

DOMAIN = "laifen_l1_pro"
NAME_PREFIX = "LFFL01-P"
CONF_CONNECTION_MODE = "connection_mode"
CONF_ON_DEMAND = "on_demand"
CONF_REFRESH_INTERVAL = "refresh_interval_seconds"
DEFAULT_REFRESH_INTERVAL = 60


class ConnectionMode(StrEnum):
    CONTINUOUS = "continuous"
    ON_DEMAND = "on_demand"
    INTERVAL = "interval"


def connection_mode_from_options(options: Mapping[str, Any]) -> ConnectionMode:
    try:
        return ConnectionMode(options.get(CONF_CONNECTION_MODE))
    except ValueError:
        return ConnectionMode.ON_DEMAND if options.get(CONF_ON_DEMAND) is True else ConnectionMode.CONTINUOUS


def validate_refresh_interval(value: Any) -> int:
    try:
        if type(value) in (int, float) and value > 0 and isfinite(value) and value % 1 == 0:
            return int(value)
    except OverflowError:
        pass
    raise ValueError("refresh interval must be a positive integer number of seconds")


def refresh_interval_from_options(options: Mapping[str, Any]) -> int:
    try:
        return validate_refresh_interval(options.get(CONF_REFRESH_INTERVAL))
    except ValueError:
        return DEFAULT_REFRESH_INTERVAL
