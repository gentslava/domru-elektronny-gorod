"""App brand profiles shared by Home Assistant and standalone Bridge.

Оба мобильных приложения оператора («Мой Дом» и «Умный Дом.ру») имеют общую
кодовую базу и различаются только набором полей из `AppBrand` (APK 9.12.0 / 9.13.0,
A-156). Firebase-идентификаторы публичны, как и `BASE_API_URL` (ADR-0011).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final

from .const import OPERATOR_ID_ELEKTRONNY_GOROD


@dataclass(frozen=True, slots=True)
class AppBrand:
    """Всё, чем одна сборка приложения отличается от другой в сети."""

    code: str
    app_id: int
    sip_push_app_id: str
    fcm_project_id: str
    fcm_app_id: str
    fcm_api_key: str
    fcm_sender_id: str
    fcm_bundle_id: str


MY_HOME: Final = AppBrand(
    code="ntk",
    app_id=2,
    sip_push_app_id="com.novotelecom.domophone",
    fcm_project_id="ntk-myhome",
    fcm_app_id="1:369367231553:android:323a999f9f228a40",
    fcm_api_key="AIzaSyB_26K8ZB7iu7qZBpBf5c4NLgvTC3Yrgpk",
    fcm_sender_id="369367231553",
    fcm_bundle_id="ru.inetra.intercom",
)

SMART_DOMRU: Final = AppBrand(
    code="erth",
    app_id=4,
    sip_push_app_id="erth",
    fcm_project_id="myhome-3b9cc",
    fcm_app_id="1:1024394110794:android:aeead8f4e9e57a23",
    fcm_api_key="AIzaSyDzAFxlGvy2IUkW896Kxpq3CZ-SqlUBy9s",
    fcm_sender_id="1024394110794",
    fcm_bundle_id="com.ertelecom.smarthome",
)

BRANDS: Final = {brand.code: brand for brand in (MY_HOME, SMART_DOMRU)}


def brand_for_operator(operator_id: Any) -> AppBrand | None:
    """Приложение для договора этого оператора (A-156)."""
    try:
        operator = int(str(operator_id))
    except ValueError:
        return None
    if operator == OPERATOR_ID_ELEKTRONNY_GOROD:
        return MY_HOME
    return SMART_DOMRU


def brand_for_places(places: Iterable[Mapping[str, Any]] | None) -> AppBrand | None:
    """Приложение по `place.operatorId` из `subscriber-places`.

    Решение возвращается только если все адреса относятся к одному оператору.
    """
    operators = {
        str(place.get("operatorId"))
        for subscriber_place in places or []
        if isinstance(place := subscriber_place.get("place"), Mapping)
        and place.get("operatorId") is not None
    }
    if len(operators) != 1:
        return None
    return brand_for_operator(operators.pop())
