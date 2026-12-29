"""Operator client adapter, account identity matching, and brand helpers over myhome_core."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import logging
from typing import Any, Literal

from aiohttp import ClientError, ClientSession
from myhome_core import (
    BRANDS,
    CoreHTTP,
    CoreOperatorClient,
    OperatorMessageError,
    ServicePipeBlockError,
    Time,
    UserAgent,
    brand_for_operator,
    brand_for_places,
    hash_password,
    hash_password_timestamp,
)

from .storage import OperatorAccount

_LOGGER = logging.getLogger(__name__)
_KNOWN_AUTH_ERRORS = frozenset(
    {
        "cannot_connect",
        "contract_problem",
        "invalid_code",
        "invalid_login",
        "invalid_password",
        "limit_exceeded",
        "missing_phone",
        "no_contracts",
        "operator_message",
        "operator_refused",
        "planned_work",
        "unauthorized",
        "unknown_account",
        "unknown_status",
        "unregistered",
        "waf_blocked",
    }
)


class OnboardingError(RuntimeError):
    """Sanitized operator onboarding or account-lifecycle failure without secrets."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ContractChoice:
    """Client-safe summary of one selectable operator contract."""

    key: str
    operator_id: int
    brand_hint: str
    address: str
    account_id: str | None
    subscriber_id: str | None

    def to_dict(self) -> dict[str, Any]:
        """Serialize contract summary for API responses without internal fields."""
        return {
            "key": self.key,
            "operator_id": self.operator_id,
            "brand_hint": self.brand_hint,
            "address": self.address,
            "account_id": self.account_id,
            "subscriber_id": self.subscriber_id,
        }


@dataclass(frozen=True)
class AccountSnapshot:
    """Non-secret status snapshot of the persisted operator account."""

    connected: bool
    account_id: str | None = None
    subscriber_id: str | None = None
    name: str | None = None
    operator_id: str | None = None
    brand_hint: str | None = None
    auth_status: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return safe status mapping excluding tokens and device identifiers."""
        return {
            "connected": self.connected,
            "account_id": self.account_id,
            "subscriber_id": self.subscriber_id,
            "name": self.name,
            "operator_id": self.operator_id,
            "brand_hint": self.brand_hint,
            "auth_status": self.auth_status,
        }


OnboardingMode = Literal["connect", "reauth"]
OnboardingStep = Literal["password", "contract", "sms", "done"]
PendingStep = Literal["password", "contract", "sms"]


@dataclass
class PendingOnboarding:
    """In-memory-only pending onboarding state; never persisted to state.json."""

    flow_id: str
    mode: OnboardingMode
    step: PendingStep
    epoch: int
    expires_at: float
    user_agent: UserAgent
    phone: str
    operator_id: str = "null"
    contracts_by_key: dict[str, dict[str, Any]] = field(default_factory=dict)
    contract_choices: tuple[ContractChoice, ...] = ()
    selected_contract: dict[str, Any] | None = None
    in_flight: bool = False


@dataclass(frozen=True)
class OnboardingStepResult:
    """Public state transition output without credentials or raw phone numbers."""

    flow_id: str | None
    mode: OnboardingMode
    step: OnboardingStep
    contracts: tuple[ContractChoice, ...] = ()
    account: AccountSnapshot | None = None


class BridgeOperatorClient(CoreOperatorClient):
    """Thin CoreOperatorClient wrapper caching fetched places for brand inference."""

    def __init__(self, http: CoreHTTP) -> None:
        super().__init__(http, logger=_LOGGER)
        self.last_places: list[dict[str, Any]] | None = None

    async def query_places(self, place_id: str = "") -> list[dict[str, Any]]:
        """Delegate `/rest/v3/subscriber-places` once and retain the list in RAM."""
        places = await super().query_places(place_id)
        if not place_id and isinstance(places, list):
            self.last_places = places
        return places


def build_operator_client(
    session: ClientSession,
    user_agent: UserAgent,
    *,
    access_token: str | None = None,
    refresh_token: str | None = None,
    operator: str | None = None,
    phone: str | None = None,
    api_base_url: str | None = None,
) -> BridgeOperatorClient:
    """Construct a myhome_core client reusing Bridge's shared aiohttp session."""
    resolved_op = None if operator in (None, "null") else operator
    http = CoreHTTP(
        lambda: session,
        user_agent,
        access_token,
        refresh_token,
        resolved_op,
        logger=_LOGGER,
    )
    if api_base_url:
        http._base_url = api_base_url.strip().rstrip("/")
    client = BridgeOperatorClient(http)
    if phone is not None:
        client._phone = phone
    return client


def make_pending_onboarding(
    *,
    flow_id: str,
    mode: OnboardingMode,
    epoch: int,
    expires_at: float,
    user_agent: UserAgent,
    phone: str,
    operator_id: str,
) -> PendingOnboarding:
    """Construct initial in-memory password-step onboarding state."""
    return PendingOnboarding(
        flow_id=flow_id,
        mode=mode,
        step="password",
        epoch=epoch,
        expires_at=expires_at,
        user_agent=user_agent,
        phone=phone,
        operator_id=operator_id,
    )


def build_pending_client(
    session: ClientSession, pending: PendingOnboarding, *, api_base_url: str | None = None
) -> BridgeOperatorClient:
    """Build an operator client bound to an active pending onboarding flow."""
    return build_operator_client(
        session,
        pending.user_agent,
        operator=pending.operator_id,
        phone=pending.phone,
        api_base_url=api_base_url,
    )


def apply_auth_to_client(
    pending: PendingOnboarding, client: BridgeOperatorClient, auth: dict[str, Any]
) -> str:
    """Apply verified auth payload credentials to pending UA and HTTP client."""
    token, refresh, operator_id = extract_auth_credentials(
        auth, default_operator_id=pending.operator_id
    )
    pending.user_agent.operator_id = operator_id
    pending.user_agent.brand = (
        BRANDS.get(brand_hint_for_operator(operator_id)) or pending.user_agent.brand
    )
    client.http.access_token = token
    client.http._refresh_token = refresh
    return operator_id


def snapshot_from_account(account: OperatorAccount | None) -> AccountSnapshot:
    """Project OperatorAccount to a secret-free status snapshot."""
    if account is None:
        return AccountSnapshot(connected=False)
    return AccountSnapshot(
        connected=True,
        account_id=account.account_id,
        subscriber_id=account.subscriber_id,
        name=account.name,
        operator_id=account.operator_id,
        brand_hint=account.brand_hint,
        auth_status=account.auth_status,
    )


def brand_hint_for_operator(operator_id: object) -> str:
    """Map numeric or string operatorId via canonical `myhome_core.brand`."""
    if isinstance(operator_id, bool) or operator_id is None:
        return "unknown"
    brand = brand_for_operator(str(operator_id).strip())
    return brand.code if brand is not None else "unknown"


def infer_brand_hint(operator_id: str, places: list[dict[str, Any]] | None) -> str:
    """Resolve display brand via `myhome_core.brand` without guessing when unknown."""
    direct = brand_hint_for_operator(operator_id)
    if direct != "unknown":
        return direct
    inferred = brand_for_places(places)
    return inferred.code if inferred is not None else "unknown"


def validate_access_token(raw_token: str) -> str:
    """Validate manual fallback access_token against empty input and header injection."""
    token = raw_token.strip()
    if not token or any(ord(ch) < 32 or ord(ch) == 127 for ch in token):
        raise OnboardingError("invalid_token")
    return token


def _id_text(value: object) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    return text or None


def build_contract_choices(
    contracts: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], tuple[ContractChoice, ...]]:
    """Index contracts by subscriberId or positional `#index` like HA config_flow."""
    by_key: dict[str, dict[str, Any]] = {}
    choices: list[ContractChoice] = []
    for index, contract in enumerate(contracts):
        sub_id = _id_text(contract.get("subscriberId"))
        key = sub_id or f"#{index}"
        if key in by_key:
            key = f"#{index}"
        by_key[key] = contract
        op_id = int(contract["operatorId"])
        choices.append(
            ContractChoice(
                key=key,
                operator_id=op_id,
                brand_hint=brand_hint_for_operator(op_id),
                address=str(contract.get("address") or ""),
                account_id=_id_text(contract.get("accountId")),
                subscriber_id=sub_id,
            )
        )
    return by_key, tuple(choices)


def is_same_account(
    stored: OperatorAccount, account_id: str | None, subscriber_id: str | None
) -> bool:
    """Verify S-31 reauth account identity against persisted account & subscriber IDs."""
    if not account_id or not subscriber_id:
        return False
    if stored.subscriber_id and stored.subscriber_id != subscriber_id:
        return False
    if stored.account_id and stored.account_id != account_id:
        return False
    return bool(stored.subscriber_id or stored.account_id)


def resolve_subscriber_identity(
    subscriber: Mapping[str, Any],
    *,
    contract: Mapping[str, Any] | None = None,
    reauth_account: OperatorAccount | None = None,
) -> tuple[str, str, str]:
    """Extract `(account_id, subscriber_id, name)` enforcing contract and S-31 reauth match."""
    found_sub = _id_text(subscriber.get("id"))
    found_acc = _id_text(subscriber.get("accountId"))
    name = subscriber.get("name")
    if reauth_account is not None:
        if reauth_account.subscriber_id and found_sub != reauth_account.subscriber_id:
            raise OnboardingError("wrong_account")
        merged_acc = found_acc or reauth_account.account_id
    elif contract is not None:
        contract_sub = _id_text(contract.get("subscriberId"))
        if contract_sub is not None and found_sub != contract_sub:
            raise OnboardingError("no_contracts")
        merged_acc = _id_text(contract.get("accountId")) or found_acc
    else:
        merged_acc = found_acc
    if not isinstance(name, str) or not name or not merged_acc or not found_sub:
        raise OnboardingError("unknown_account")
    if reauth_account is not None and not is_same_account(reauth_account, merged_acc, found_sub):
        raise OnboardingError("wrong_account")
    return merged_acc, found_sub, name


def clone_user_agent(raw: dict[str, Any] | None) -> UserAgent:
    """Create fresh UserAgent or restore persisted fingerprint (preserving uuid for S-14)."""
    ua = UserAgent()
    if raw is not None:
        ua.from_json(raw)
    return ua


def extract_auth_credentials(
    auth: Any, *, default_operator_id: str
) -> tuple[str, str | None, str]:
    """Extract and validate access/refresh tokens and operatorId from auth payload."""
    token = auth.get("accessToken") if isinstance(auth, dict) else None
    if not isinstance(token, str) or not token.strip():
        raise OnboardingError("unknown_status")
    raw_refresh = auth.get("refreshToken")
    refresh = raw_refresh if isinstance(raw_refresh, str) and raw_refresh else None
    raw_op = auth.get("operatorId")
    operator_id = str(raw_op) if raw_op is not None else default_operator_id
    return token, refresh, operator_id


def build_confirmed_account(
    *,
    account_id: str,
    subscriber_id: str,
    name: str,
    operator_id: str,
    last_places: list[dict[str, Any]] | None,
    access_token: str,
    refresh_token: str | None,
    ua: UserAgent,
) -> OperatorAccount:
    """Build persisted OperatorAccount dataclass from verified subscriber identity."""
    ua.account_id = account_id
    brand_hint = infer_brand_hint(operator_id, last_places)
    ua.brand = BRANDS.get(brand_hint)
    return OperatorAccount(
        account_id=account_id,
        subscriber_id=subscriber_id,
        name=name,
        operator_id=operator_id,
        brand_hint=brand_hint,
        access_token=access_token,
        refresh_token=refresh_token,
        user_agent=ua.json(),
        auth_status="ok",
    )


def validate_mode_entry(
    existing: OperatorAccount | None, mode: OnboardingMode
) -> OperatorAccount | None:
    """Validate whether connect/reauth may proceed given current persisted account."""
    if mode == "connect" and existing is not None:
        raise OnboardingError("wrong_account_disconnect_first")
    if mode == "reauth" and existing is None:
        raise OnboardingError("account_not_connected")
    return existing


def validate_commit_target(
    existing: OperatorAccount | None, mode: OnboardingMode, account: OperatorAccount
) -> None:
    """Re-verify connect/S-31 reauth invariants immediately before persistence."""
    if mode == "connect" and existing is not None:
        raise OnboardingError("wrong_account_disconnect_first")
    if mode == "reauth" and (
        existing is None
        or not is_same_account(existing, account.account_id, account.subscriber_id)
    ):
        raise OnboardingError("wrong_account")


def build_new_account_from_subscriber(
    subscriber: Mapping[str, Any],
    *,
    contract: Mapping[str, Any] | None,
    reauth_account: OperatorAccount | None,
    operator_id: str,
    last_places: list[dict[str, Any]] | None,
    http: CoreHTTP,
) -> OperatorAccount:
    """Resolve subscriber identity and assemble confirmed OperatorAccount."""
    account_id, subscriber_id, name = resolve_subscriber_identity(
        subscriber, contract=contract, reauth_account=reauth_account
    )
    assert http.access_token is not None
    return build_confirmed_account(
        account_id=account_id,
        subscriber_id=subscriber_id,
        name=name,
        operator_id=operator_id,
        last_places=last_places,
        access_token=http.access_token,
        refresh_token=http._refresh_token,
        ua=http.user_agent,
    )


def build_password_hashes(phone: str, password: str) -> tuple[str, str, str]:
    """Compute timestamp, hash1, and timestamped hash2 for operator password login."""
    ts = Time()
    return ts.get_timestamp(), hash_password(password), hash_password_timestamp(
        phone, password, ts.get_simpletime()
    )


def map_auth_exception(err: Exception) -> OnboardingError:
    """Convert myhome_core / transport exceptions into sanitized OnboardingError."""
    if isinstance(err, OnboardingError):
        return err
    if isinstance(err, OperatorMessageError):
        return OnboardingError("operator_message", err.message)
    if isinstance(err, ServicePipeBlockError):
        return OnboardingError("waf_blocked")
    if isinstance(err, ValueError):
        key = str(err)
        return OnboardingError(key if key in _KNOWN_AUTH_ERRORS else "unknown_status")
    if isinstance(err, (TimeoutError, OSError, ClientError)):
        return OnboardingError("cannot_connect")
    return OnboardingError("unknown_status")
