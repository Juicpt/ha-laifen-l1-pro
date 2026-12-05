"""Integration identifiers shared by HA platforms."""
from collections.abc import Mapping
from enum import StrEnum
from typing import Any

DOMAIN = "laifen_l1_pro"
NAME_PREFIX = "LFFL01-P"
CONF_CONNECTION_MODE = "connection_mode"
CONF_ON_DEMAND = "on_demand"


class ConnectionMode(StrEnum):
    CONTINUOUS = "continuous"
    ON_DEMAND = "on_demand"


def connection_mode_from_options(options: Mapping[str, Any]) -> ConnectionMode:
    try:
        return ConnectionMode(options.get(CONF_CONNECTION_MODE))
    except ValueError:
        return ConnectionMode.ON_DEMAND if options.get(CONF_ON_DEMAND) is True else ConnectionMode.CONTINUOUS
