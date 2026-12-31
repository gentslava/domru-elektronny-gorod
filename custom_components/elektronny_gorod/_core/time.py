"""UTC auth timestamp helpers matching mobile client format."""

from __future__ import annotations

from datetime import UTC, datetime


class Time:
    """Метки времени для входа — в том виде, в каком их шлёт приложение."""

    def __init__(self) -> None:
        self.time: datetime = datetime.now(UTC)

    def get_timestamp(self) -> str:
        """ISO с миллисекундами и `Z` вместо смещения — формат приложения."""
        naive = self.time.replace(tzinfo=None)
        return f"{naive.isoformat(timespec='milliseconds')}Z"

    def get_simpletime(self) -> str:
        """Return compact YYYYmmddHHMMSS timestamp used in hash2."""
        return self.time.strftime("%Y%m%d%H%M%S")
