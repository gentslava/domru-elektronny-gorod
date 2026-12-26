# Runbook: Testing

Как запускать тесты. План тестов — в [`testing/strategy.md`](../../testing/strategy.md).

## Текущий статус

Suite зелёный; config flow и миграции покрыты реальными PHC-тестами. Состав модулей, инварианты и известные gaps ведутся в [`testing/strategy.md`](../../testing/strategy.md), а не дублируются здесь.

## Установка

Пины — те же, что в CI (`PHC_VERSION` и `HA_VERSION` в `env` workflow); копий версий здесь нет, чтобы не разъехаться. Сборки PHC под HA 2026.12 нет, поэтому ядро ставится поверх неё вторым шагом; pip печатает конфликт с пином PHC — это ожидаемо.

```bash
pin() { sed -n "s/^  $1: '\(.*\)'/\1/p" .github/workflows/python-tests.yaml; }
python3.14 -m venv .venv
.venv/bin/pip install "pytest-homeassistant-custom-component==$(pin PHC_VERSION)"
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pip install "homeassistant==$(pin HA_VERSION)"
# PyAV для remux-тестов архива — версия из manifest `stream` установленного ядра
.venv/bin/pip install "$(.venv/bin/python -c 'import importlib.util, json, pathlib; m = pathlib.Path(importlib.util.find_spec("homeassistant").origin).parent / "components/stream/manifest.json"; print(next(r for r in json.loads(m.read_text())["requirements"] if r.startswith("av==")))')"
# go2rtc-client для тестов с настоящим WebRTC-провайдером go2rtc ядра — версия из manifest `go2rtc`
.venv/bin/pip install "$(.venv/bin/python -c 'import importlib.util, json, pathlib; m = pathlib.Path(importlib.util.find_spec("homeassistant").origin).parent / "components/go2rtc/manifest.json"; print(next(r for r in json.loads(m.read_text())["requirements"] if r.startswith("go2rtc-client==")))')"
# habluetooth из manifest `bluetooth` ядра — иначе `home-assistant-bluetooth` тянет 10.x без `recover_adapter` для фикстуры PHC
.venv/bin/pip install "$(.venv/bin/python -c 'import importlib.util, json, pathlib; m = pathlib.Path(importlib.util.find_spec("homeassistant").origin).parent / "components/bluetooth/manifest.json"; print(next(r for r in json.loads(m.read_text())["requirements"] if r.startswith("habluetooth==")))')"
```

## Запуск

Пока PHC под HA 2026.12 не вышел, plain `pytest` на этом окружении не стартует: плагин PHC импортирует `httpx` раньше ядра и берёт `_clear_logger_overwrites` по старому пути. Обход — тот же, что в шаге «Run pytest» CI (там же обоснование каждой строки); `eg_pytest` ниже — его локальная копия, которая уходит вместе с ним.

```bash
eg_pytest() {
  PYTHONPATH=. .venv/bin/python -c 'import sys, homeassistant
from homeassistant.components import logger
from homeassistant.components.logger import helpers
logger._clear_logger_overwrites = helpers._clear_logger_overwrites
import pytest
sys.exit(pytest.main(sys.argv[1:]))' "$@"
}

# все тесты (канонический локальный gate)
eg_pytest tests/ -q

# конкретный файл
eg_pytest tests/test_config_flow.py -v

# конкретный тест
eg_pytest tests/test_config_flow.py::test_user_phone_sms_skip_go2rtc -v

# с покрытием, как в CI
eg_pytest tests/ --cov=custom_components.elektronny_gorod --cov-branch \
    --cov-report=term-missing --cov-report=xml -q
```

После выхода PHC под 2026.12 `HA_VERSION` и обход удаляются, и запуск снова — `PYTHONPATH=. .venv/bin/pytest tests/ -q`.

## Проверка при замене теста

Сначала определите риск по [правилу выбора теста](../../../.agents/rules/test-coverage.md) и [примерам](../../testing/strategy.md#проверка-ценности-теста). Запишите прежнюю проверку, ожидаемое последствие ошибки и тест, который теперь его обнаружит. Для дубля укажите, где останется самостоятельная проверка.

В изолированной копии сравните результаты на неизменённом продукте и с одной контролируемой поломкой. Для тестов, чувствительных к тексту исходника, отдельно проверьте безвредное переименование. При изменении рецепта во время пробы синхронно измените его копии, если их сравнивает отдельный тест. Убедитесь, что падает именно проверка результата. Не переносите экспериментальные поломки в рабочую ветку.

Запускайте профильные проверки через `eg_pytest` из раздела выше или `npm test` в `website/` и `frontend/`. После замены проверьте затронутые наборы целиком. Сохраняйте в ревью причину падения, остаточные ограничения и прогоны на подготовленной версии. Вывод о доставке уведомления на экран или о звуке из физической колонки требует отдельного наблюдения на устройстве.

## Mock-стратегия

| Что мокаем | Чем | Когда |
|---|---|---|
| HTTP к `myhome.proptech.ru` | `AsyncMock` на `api.http.*` / mock сессии | API и config-flow tests |
| HA core (`hass`, ConfigEntry) | `pytest-homeassistant-custom-component` | все integration tests |
| `async_setup_entry` для config-flow | `patch` | как в текущем conftest.py |
| go2rtc HTTP | прямой mock `session.*` | go2rtc tests |
| Время / UUID | `unittest.mock.patch` | для стабильных fixtures |

## Config flow examples

Исполняемые примеры находятся в `tests/test_config_flow.py`; миграции — в `tests/test_init.py`. Не копируйте fixtures в runbook: тесты являются source of truth и проверяются CI.

## Что НЕ делать

- 🔴 Не «исправлять» тест, чтобы он зелёный при сломанном коде.
- 🔴 Не использовать реальный API оператора в тестах (rate limits + privacy).
- 🔴 Не оставлять `print()` / реальный network в тестах.

## CI

`.github/workflows/python-tests.yaml` запускает pytest на минимальной поддерживаемой версии Home Assistant. Для PR и push в `master` учитываются также изменения в `blueprints/**` и `website/src/data/automations.ts`.

## Quality gate

`TESTS_PASS` — требуется для merge.

## Next reading

- [`../../testing/strategy.md`](../../testing/strategy.md) — полный test plan
- [`../quality-gates.md`](../quality-gates.md) — критерии TESTS_PASS
