"""Every user-visible HA exception carries a translated key in strings, en, and ru.

Closes Gold IQS `exception-translations` across the integration package:
1. AST scan verifies every HA exception raised/returned in `custom_components/`
   passes `translation_domain=DOMAIN` and a literal `translation_key` (except
   core's `Unauthorized`, which takes no translation arguments).
2. `strings.json`, `translations/en.json`, and `translations/ru.json` stay in
   exact 1-to-1 parity for `exceptions` keys and format placeholders.
3. Real HA translation loading resolves every media_source and coordinator key
   in both `en` and `ru`, and `str(err)` renders the English message when HA's
   exception translation cache is warm.
"""

from __future__ import annotations

import ast
import json
import string
from pathlib import Path

import pytest
from homeassistant.components.media_player import BrowseError
from homeassistant.components.media_source.error import Unresolvable
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import translation
from homeassistant.helpers.update_coordinator import (
    UpdateFailed,
    UpdateFailedUnreachable,
)

from custom_components.elektronny_gorod.const import DOMAIN

_PACKAGE = Path(__file__).parents[1] / "custom_components" / "elektronny_gorod"
_TRANSLATION_FILES = (
    "strings.json",
    "translations/en.json",
    "translations/ru.json",
)

# All HomeAssistantError subclasses that support `translation_domain`/`translation_key`.
# HA core's `Unauthorized`/`UnknownUser` are intentionally excluded: their `__init__`
# accepts permission/context metadata only and does not support translation arguments.
_TRANSLATABLE_EXCEPTIONS = frozenset(
    {
        "BrowseError",
        "ConfigEntryAuthFailed",
        "ConfigEntryError",
        "ConfigEntryNotReady",
        "HomeAssistantError",
        "ServiceValidationError",
        "Unresolvable",
        "UpdateFailed",
        "UpdateFailedUnreachable",
    }
)

_MEDIA_AND_COORDINATOR_KEYS = {
    "media_unknown_item": (
        "Unknown media item.",
        "Неизвестный элемент медиа.",
    ),
    "media_archive_unavailable": (
        "Archive is temporarily unavailable.",
        "Архив временно недоступен.",
    ),
    "media_recording_unavailable": (
        "Recording is not available.",
        "Запись недоступна.",
    ),
    "media_live_unavailable": (
        "Live view is not available.",
        "Просмотр в реальном времени недоступен.",
    ),
    "auth_token_rejected": (
        "Operator rejected the access token. Re-authenticate the integration.",
        "Оператор отклонил токен доступа. Выполните повторный вход в интеграцию.",
    ),
    "servicepipe_blocked": (
        "Operator protection temporarily blocked the request.",
        "Защита оператора временно заблокировала запрос.",
    ),
    "update_unreachable": (
        "Unable to reach the operator API.",
        "Не удалось связаться с сервером оператора.",
    ),
    "update_failed": (
        "Failed to refresh data from the operator.",
        "Не удалось обновить данные у оператора.",
    ),
}


def _load_exceptions(relative_path: str) -> dict[str, dict[str, str]]:
    data = json.loads((_PACKAGE / relative_path).read_text(encoding="utf-8"))
    return data["exceptions"]


def _placeholders(template: str) -> set[str]:
    return {
        field_name
        for _, field_name, _, _ in string.Formatter().parse(template)
        if field_name is not None
    }


def _dotted_name(node: ast.AST) -> str | None:
    """Return dotted attribute chain (e.g. `a.b.c`) or `None` for non-name chains."""
    parts: list[str] = []
    cur: ast.AST = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if not isinstance(cur, ast.Name):
        return None
    parts.append(cur.id)
    return ".".join(reversed(parts))


def _collect_import_aliases(
    tree: ast.AST,
) -> tuple[dict[str, str], dict[str, str], set[str]]:
    """Collect per-module `(class_aliases, module_aliases, domain_aliases)`."""
    class_aliases: dict[str, str] = {
        name: name for name in _TRANSLATABLE_EXCEPTIONS
    }
    module_aliases: dict[str, str] = {}
    domain_aliases: set[str] = {"DOMAIN"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[0]
                module_aliases[local] = alias.name
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            for alias in node.names:
                local = alias.asname or alias.name
                if alias.name in _TRANSLATABLE_EXCEPTIONS:
                    class_aliases[local] = alias.name
                elif alias.name == "DOMAIN":
                    domain_aliases.add(local)
                else:
                    module_aliases[local] = (
                        f"{base}.{alias.name}" if base else alias.name
                    )
    return class_aliases, module_aliases, domain_aliases


def _resolve_exception_name(
    expr: ast.AST,
    class_aliases: dict[str, str],
    module_aliases: dict[str, str],
) -> str | None:
    """Resolve a Name or dotted Attribute expression to a translatable exception."""
    if isinstance(expr, ast.Name):
        return class_aliases.get(expr.id)
    if not isinstance(expr, ast.Attribute) or expr.attr not in _TRANSLATABLE_EXCEPTIONS:
        return None
    prefix = _dotted_name(expr.value)
    if prefix is None:
        return None
    head = prefix.split(".", 1)[0]
    if head in module_aliases or not module_aliases:
        return expr.attr
    return None


def _check_exception_call(
    node: ast.Call,
    name: str,
    label: str,
    domain_aliases: set[str],
    used_keys: set[str],
    violations: list[str],
) -> None:
    """Validate that one translatable exception call uses domain and literal key."""
    kw = {k.arg: k.value for k in node.keywords if k.arg is not None}
    domain_node = kw.get("translation_domain")
    key_node = kw.get("translation_key")

    if node.args:
        violations.append(
            f"{label}:{node.lineno}: {name} passes positional message arg"
        )
    if not (isinstance(domain_node, ast.Name) and domain_node.id in domain_aliases):
        violations.append(
            f"{label}:{node.lineno}: {name} missing translation_domain=DOMAIN"
        )
    if isinstance(key_node, ast.Constant) and isinstance(key_node.value, str):
        used_keys.add(key_node.value)
    else:
        violations.append(
            f"{label}:{node.lineno}: {name} missing literal translation_key"
        )


def _scan_source(source: str, label: str) -> tuple[set[str], list[str]]:
    """Scan one Python module source for untranslated HA exceptions."""
    tree = ast.parse(source, filename=label)
    class_aliases, module_aliases, domain_aliases = _collect_import_aliases(tree)
    used_keys: set[str] = set()
    violations: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if name := _resolve_exception_name(
                node.func, class_aliases, module_aliases
            ):
                _check_exception_call(
                    node, name, label, domain_aliases, used_keys, violations
                )
        elif (
            isinstance(node, ast.Raise)
            and node.exc is not None
            and not isinstance(node.exc, ast.Call)
            and (name := _resolve_exception_name(node.exc, class_aliases, module_aliases))
        ):
            violations.append(f"{label}:{node.lineno}: bare raise of {name}")

    return used_keys, violations


def _scan_exception_calls() -> tuple[set[str], list[str]]:
    """Return `(used_keys, violations)` for every translatable HA exception."""
    used_keys: set[str] = set()
    violations: list[str] = []

    for path in sorted(_PACKAGE.rglob("*.py")):
        rel = path.relative_to(_PACKAGE).as_posix()
        file_keys, file_violations = _scan_source(
            path.read_text(encoding="utf-8"), rel
        )
        used_keys |= file_keys
        violations.extend(file_violations)

    return used_keys, violations


def test_every_ha_exception_in_integration_is_translated() -> None:
    """No bare/untranslated HA exceptions remain in custom_components/."""
    used_keys, violations = _scan_exception_calls()

    assert violations == []
    assert set(_MEDIA_AND_COORDINATOR_KEYS) <= used_keys


@pytest.mark.parametrize(
    ("snippet", "expected_fragment"),
    [
        pytest.param(
            "raise BrowseError\n",
            "bare raise of BrowseError",
            id="bare-name-raise",
        ),
        pytest.param(
            "raise media_player.BrowseError\n",
            "bare raise of BrowseError",
            id="bare-attribute-raise",
        ),
        pytest.param(
            "from homeassistant.components.media_player import BrowseError as BE\n"
            'raise BE("raw")\n',
            "BrowseError passes positional message arg",
            id="aliased-from-import-call",
        ),
        pytest.param(
            "from homeassistant.components.media_player import BrowseError as BE\n"
            "raise BE\n",
            "bare raise of BrowseError",
            id="aliased-from-import-bare",
        ),
        pytest.param(
            "import homeassistant.components.media_player as mp\n"
            'raise mp.BrowseError("raw")\n',
            "BrowseError passes positional message arg",
            id="aliased-module-import-call",
        ),
        pytest.param(
            "import homeassistant.components.media_player as mp\n"
            "raise mp.BrowseError\n",
            "bare raise of BrowseError",
            id="aliased-module-import-bare",
        ),
        pytest.param(
            'raise BrowseError("raw")\n',
            "BrowseError passes positional message arg",
            id="untranslated-call",
        ),
    ],
)
def test_ast_checker_catches_bare_aliased_and_untranslated_raises(
    snippet: str, expected_fragment: str
) -> None:
    """Negative guard: AST scanner rejects bare raises, aliased imports, and raw calls."""
    _, violations = _scan_source(snippet, "sample.py")

    assert violations, f"expected violation for:\n{snippet}"
    assert any(expected_fragment in item for item in violations), violations


def test_ast_checker_accepts_aliased_translated_raise() -> None:
    """Positive guard: aliased exception with domain + literal key passes cleanly."""
    snippet = (
        "from homeassistant.components.media_player import BrowseError as BE\n"
        'raise BE(translation_domain=DOMAIN, translation_key="media_unknown_item")\n'
    )
    used_keys, violations = _scan_source(snippet, "sample.py")

    assert violations == []
    assert used_keys == {"media_unknown_item"}


def test_exception_translation_files_match_one_to_one() -> None:
    """`strings.json`, `en.json`, and `ru.json` define identical exception keys."""
    strings = _load_exceptions("strings.json")
    en = _load_exceptions("translations/en.json")
    ru = _load_exceptions("translations/ru.json")

    assert set(strings) == set(en) == set(ru)
    used_keys, _ = _scan_exception_calls()
    assert used_keys == set(strings)

    for key in strings:
        for label, table in (("strings.json", strings), ("en.json", en), ("ru.json", ru)):
            msg = table[key].get("message")
            assert isinstance(msg, str) and msg.strip(), f"{label}: empty {key}"
        assert (
            _placeholders(strings[key]["message"])
            == _placeholders(en[key]["message"])
            == _placeholders(ru[key]["message"])
        ), f"placeholder mismatch for {key}"


@pytest.mark.parametrize(
    ("language", "index"),
    [
        ("en", 0),
        ("ru", 1),
    ],
)
async def test_new_exception_keys_resolve_in_ha_translations(
    hass: HomeAssistant, language: str, index: int
) -> None:
    """Real HA translation loader serves every media_source & coordinator key."""
    fetched = await translation.async_get_translations(
        hass, language, "exceptions", {DOMAIN}
    )
    for key, pair in _MEDIA_AND_COORDINATOR_KEYS.items():
        full_key = f"component.{DOMAIN}.exceptions.{key}.message"
        assert fetched.get(full_key) == pair[index], (language, key)


@pytest.mark.parametrize(
    ("exc_cls", "key"),
    [
        (BrowseError, "media_unknown_item"),
        (BrowseError, "media_archive_unavailable"),
        (Unresolvable, "media_unknown_item"),
        (Unresolvable, "media_archive_unavailable"),
        (Unresolvable, "media_recording_unavailable"),
        (Unresolvable, "media_live_unavailable"),
        (ConfigEntryAuthFailed, "auth_token_rejected"),
        (UpdateFailed, "servicepipe_blocked"),
        (UpdateFailedUnreachable, "update_unreachable"),
        (UpdateFailed, "update_failed"),
    ],
)
async def test_exception_str_renders_english_message_from_ha_cache(
    hass: HomeAssistant, exc_cls: type[HomeAssistantError], key: str
) -> None:
    """HA renders translated English text when `str(err)` is called with warm cache."""
    hass.config.components.add(DOMAIN)
    await translation.async_get_translations(hass, "en", "exceptions", {DOMAIN})

    err = exc_cls(translation_domain=DOMAIN, translation_key=key)

    assert err.translation_domain == DOMAIN
    assert err.translation_key == key
    assert str(err) == _MEDIA_AND_COORDINATOR_KEYS[key][0].rstrip(".")
