"""HA-free core package (`myhome_core`) shared by Home Assistant and Bridge."""

from __future__ import annotations

import logging

from ._logging import (
    AUTH_PATH_MARKERS,
    REDACTED,
    SENSITIVE_KEYS,
    is_auth_path,
    redact,
    redact_path,
    redact_secrets_in_text,
)
from .auth_api import (
    PARSE_ERRORS,
    SUBSCRIBER_PLACES,
    TRANSPORT_ERRORS,
    CoreAuthMixin,
    OperatorMessageError,
    release_if_response,
)
from .brand import BRANDS, MY_HOME, SMART_DOMRU, AppBrand, brand_for_operator, brand_for_places
from .camera_api import CoreCameraMixin
from .cameras import (
    CAMERA_SOURCE_RANK,
    NEIGHBOR_ITEM_TYPE,
    NEIGHBOR_SCREEN_TYPE,
    NEIGHBOR_SECTION_TYPE,
    PlaceScreens,
    access_control_rows,
    append_camera_entries,
    camera_rank,
    collect_cameras_for_places,
    collect_intercom_cameras,
    collect_neighbor_cameras,
    collect_place_cameras,
    dedupe_cameras,
    dict_rows,
    extract_hidden_ids,
    extract_hidden_items_of_type,
    operator_list,
    parse_place_screens,
    sections_of,
)
from .const import (
    ANDROID_DEVICES,
    ANDROID_OS_VER,
    APP_VERSION,
    BASE_API_URL,
    OPERATOR_ID_ELEKTRONNY_GOROD,
)
from .helpers import (
    capped_exponential_backoff,
    dedupe_by_id,
    hash_password,
    hash_password_timestamp,
    normalize_login,
)
from .http import (
    CoreHTTP,
    OperatorResponseError,
    ServicePipeBlockError,
    error_status,
    is_service_pipe_block,
    is_unauthorized,
    redact_request_id,
)
from .intercom_api import (
    DEVICE_INSTALLATIONS_PATH,
    SUBSCRIBER_NOTIFICATIONS_PATH,
    CoreIntercomMixin,
    async_query_temporal_code,
    collect_locks_for_place,
    is_temporal_code_unavailable_error,
    parse_temporal_code_payload,
    push_device_id,
)
from .time import Time
from .user_agent import UserAgent


class CoreOperatorClient(CoreAuthMixin, CoreCameraMixin, CoreIntercomMixin):
    """Standalone operator REST client built on CoreHTTP without Home Assistant."""

    def __init__(
        self,
        http: CoreHTTP,
        *,
        logger: logging.Logger | None = None,
    ) -> None:
        self.http: CoreHTTP = http
        self._phone: str | None = None
        self._logger: logging.Logger = logger or logging.getLogger(__name__)


__all__ = [
    "ANDROID_DEVICES",
    "ANDROID_OS_VER",
    "APP_VERSION",
    "AUTH_PATH_MARKERS",
    "AppBrand",
    "BASE_API_URL",
    "BRANDS",
    "CAMERA_SOURCE_RANK",
    "CoreAuthMixin",
    "CoreCameraMixin",
    "CoreHTTP",
    "CoreIntercomMixin",
    "CoreOperatorClient",
    "DEVICE_INSTALLATIONS_PATH",
    "MY_HOME",
    "NEIGHBOR_ITEM_TYPE",
    "NEIGHBOR_SCREEN_TYPE",
    "NEIGHBOR_SECTION_TYPE",
    "OPERATOR_ID_ELEKTRONNY_GOROD",
    "OperatorMessageError",
    "OperatorResponseError",
    "PARSE_ERRORS",
    "PlaceScreens",
    "REDACTED",
    "SENSITIVE_KEYS",
    "SMART_DOMRU",
    "SUBSCRIBER_NOTIFICATIONS_PATH",
    "SUBSCRIBER_PLACES",
    "ServicePipeBlockError",
    "TRANSPORT_ERRORS",
    "Time",
    "UserAgent",
    "access_control_rows",
    "append_camera_entries",
    "async_query_temporal_code",
    "brand_for_operator",
    "brand_for_places",
    "camera_rank",
    "capped_exponential_backoff",
    "collect_cameras_for_places",
    "collect_intercom_cameras",
    "collect_locks_for_place",
    "collect_neighbor_cameras",
    "collect_place_cameras",
    "dedupe_by_id",
    "dedupe_cameras",
    "dict_rows",
    "error_status",
    "extract_hidden_ids",
    "extract_hidden_items_of_type",
    "hash_password",
    "hash_password_timestamp",
    "is_auth_path",
    "is_service_pipe_block",
    "is_temporal_code_unavailable_error",
    "is_unauthorized",
    "normalize_login",
    "operator_list",
    "parse_place_screens",
    "parse_temporal_code_payload",
    "push_device_id",
    "redact",
    "redact_path",
    "redact_request_id",
    "redact_secrets_in_text",
    "release_if_response",
    "sections_of",
]
