"""Android client User-Agent identity shared across HA and standalone Bridge."""

from __future__ import annotations

from random import choice
import uuid

from .brand import BRANDS, MY_HOME, AppBrand
from .const import ANDROID_DEVICES, ANDROID_OS_VER, APP_VERSION


class UserAgent:
    """Stable emulated Android client identity with brand profile (A-156)."""

    def __init__(self) -> None:
        rand_phone = choice(ANDROID_DEVICES)
        self.phone_manufacturer: str = rand_phone["manufacturer"]
        self.phone_model: str = rand_phone["model"]
        self.android_ver: str = ANDROID_OS_VER
        self.app_version: dict = APP_VERSION
        self.account_id: str = ""
        self.operator_id: str = "null"
        self.uuid: str = str(uuid.uuid4())
        self.place_id: str = "null"
        self.brand: AppBrand | None = None

    @property
    def app(self) -> AppBrand:
        """Бренд приложения в запросах: определённый либо «Мой Дом»."""
        return self.brand or MY_HOME

    def json(self) -> dict:
        """Serialize User-Agent identity fields."""
        return {
            "phone_manufacturer": self.phone_manufacturer,
            "phone_model": self.phone_model,
            "android_ver": self.android_ver,
            "app_version": self.app_version,
            "account_id": self.account_id,
            "operator_id": self.operator_id,
            "uuid": self.uuid,
            "place_id": self.place_id,
            "brand": self.brand.code if self.brand else None,
        }

    def from_json(self, value: dict) -> None:
        """Restore device identity while keeping `app_version` at current constant."""
        self.phone_manufacturer = value["phone_manufacturer"]
        self.phone_model = value["phone_model"]
        self.android_ver = value["android_ver"]
        self.app_version = APP_VERSION
        self.account_id = value["account_id"]
        self.operator_id = value["operator_id"]
        self.uuid = value["uuid"]
        self.place_id = value["place_id"]
        self.brand = BRANDS.get(value.get("brand") or "")

    def __str__(self) -> str:
        """Render HTTP User-Agent header value."""
        return (
            f"{self.phone_manufacturer} {self.phone_model} | "
            f"Android {self.android_ver} | {self.app.code} | "
            f"{self.app_version['name']} ({self.app_version['code']}) | "
            f"{self.account_id} | {self.operator_id} | {self.uuid} | {self.place_id}"
        )
