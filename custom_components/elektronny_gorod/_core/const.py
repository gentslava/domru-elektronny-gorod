"""Shared non-HA operator identity and device profile constants."""

from __future__ import annotations

from typing import Final

BASE_API_URL: Final = "myhome.proptech.ru"

# `operatorId` Новотелекома («Электронный город»); остальные — филиалы Дом.ру.
OPERATOR_ID_ELEKTRONNY_GOROD: Final = 1

APP_VERSION: Final = {
    "name": "9.13.0",
    "code": "91300000",
}

ANDROID_OS_VER: Final = "16"
ANDROID_DEVICES: Final = [
    {"manufacturer": "Google", "model": "Pixel 6"},
    {"manufacturer": "Google", "model": "Pixel 6 Pro"},
    {"manufacturer": "Google", "model": "Pixel 6a"},
    {"manufacturer": "Google", "model": "Pixel 7"},
    {"manufacturer": "Google", "model": "Pixel 7 Pro"},
    {"manufacturer": "Google", "model": "Pixel 7a"},
    {"manufacturer": "Google", "model": "Pixel 8"},
    {"manufacturer": "Google", "model": "Pixel 8 Pro"},
    {"manufacturer": "Google", "model": "Pixel 8a"},
    {"manufacturer": "Google", "model": "Pixel 9"},
    {"manufacturer": "Google", "model": "Pixel 9 Pro"},
    {"manufacturer": "Google", "model": "Pixel 9 Pro XL"},
    {"manufacturer": "Google", "model": "Pixel 9a"},
    {"manufacturer": "Google", "model": "Pixel 10"},
    {"manufacturer": "Google", "model": "Pixel 10 Pro"},
    {"manufacturer": "Google", "model": "Pixel 10 Pro XL"},
]
