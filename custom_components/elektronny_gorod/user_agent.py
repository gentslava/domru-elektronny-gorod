"""Home Assistant adapter for `_core.user_agent.UserAgent`."""

from __future__ import annotations

from collections.abc import Mapping
import json
from typing import Any

from ._core.brand import brand_for_operator
from ._core.user_agent import UserAgent as _CoreUserAgent
from .const import CONF_OPERATOR_ID, CONF_USER_AGENT


class UserAgent(_CoreUserAgent):
    """User-Agent with HA config-entry restoration helper (A-156)."""

    @classmethod
    def from_entry_data(cls, data: Mapping[str, Any]) -> UserAgent:
        """Восстановить User-Agent записи и согласовать бренд с её оператором."""
        agent = cls()
        agent.from_json(json.loads(data[CONF_USER_AGENT]))
        agent.brand = brand_for_operator(data[CONF_OPERATOR_ID]) or agent.brand
        return agent


__all__ = ["UserAgent"]
