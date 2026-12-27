# Contributing to Dom.ru and Elektronny Gorod for Home Assistant

> **Кратко по-русски:** спасибо за интерес к проекту! Перед открытием issue или pull request ознакомьтесь с разделами ниже. Если вы работаете с помощью AI-агента, начните с [`AGENTS.md`](AGENTS.md) и [`docs/aidd/contributing.md`](docs/aidd/contributing.md).

Thank you for contributing to the **Dom.ru and Elektronny Gorod** (`elektronny_gorod`) Home Assistant custom integration.

## Reporting Bugs and Requesting Features

Open an issue in the [GitHub issue tracker](https://github.com/gentslava/domru-elektronny-gorod/issues) and include:

1. **Versions:** Home Assistant version (minimum required version is declared in [`hacs.json`](hacs.json)) and integration version (from HACS / [`manifest.json`](custom_components/elektronny_gorod/manifest.json)).
2. **Redacted diagnostics:** download from **Settings → Devices & Services → «Дом.ру и Электронный город» → ⋮ → Download diagnostics**. Known tokens, credentials, and personal fields are redacted automatically, but please review the file before uploading.
3. **Minimal logs:** enable debug logging only for `custom_components.elektronny_gorod` and attach a short relevant excerpt — never attach a full `home-assistant.log`.
4. **Steps to reproduce** and expected vs. actual behavior.

> **Never post secrets:** do not share `access_token`, `refresh_token`, `Authorization: Bearer` headers, passwords, SMS codes, invite links, temporary-access links, or real personal data (addresses, phone numbers, contract numbers) in issues or PRs.

## Local Development Setup

Prerequisites:
- Python 3.14+ (`Requires-Python >= 3.14.2`, required by Home Assistant 2026.12+)
- A local Home Assistant development instance matching or newer than [`hacs.json`](hacs.json)
- Node.js / npm (only needed when working on `frontend/` Lovelace cards or `website/`)

### 1. Symlink the integration into your Home Assistant dev instance

```bash
HA_CONFIG_DIR=~/.homeassistant  # adjust to your HA config directory
mkdir -p "$HA_CONFIG_DIR/custom_components"
ln -s "$(pwd)/custom_components/elektronny_gorod" \
      "$HA_CONFIG_DIR/custom_components/elektronny_gorod"
```

Full local development instructions (including Hassfest and HACS Docker validation and Pyright type checking) live in [`docs/aidd/runbooks/local-development.md`](docs/aidd/runbooks/local-development.md).

### 2. Running Tests

- **Python integration tests (`pytest`):** set up `.venv` and run the `eg_pytest` wrapper documented in [`docs/aidd/runbooks/testing.md`](docs/aidd/runbooks/testing.md). Version pins live in [`.github/workflows/python-tests.yaml`](.github/workflows/python-tests.yaml), and the test strategy / coverage invariants live in [`docs/testing/strategy.md`](docs/testing/strategy.md).
- **Lovelace cards (`frontend/`):**
  ```bash
  cd frontend
  npm ci
  npm test            # Vitest suite
  npm run typecheck   # TypeScript check
  npm run build       # esbuild bundle -> custom_components/elektronny_gorod/www/eg-intercom-call-card.js
  ```
- **Product website (`website/`):**
  ```bash
  cd website
  npm ci
  npm test            # Vitest suite
  npm run typecheck   # TypeScript check
  npm run build       # Vite production build
  ```

## Code and Home Assistant Conventions

Follow [`conventions.md`](conventions.md), [`AGENTS.md`](AGENTS.md), and the Home Assistant compatibility checklist in [`docs/architecture/ha-compatibility.md`](docs/architecture/ha-compatibility.md):

- **Async-first:** no blocking I/O or `time.sleep` in the event loop; always use `homeassistant.helpers.aiohttp_client.async_get_clientsession(hass)` instead of creating `aiohttp.ClientSession`.
- **Logging:** always use lazy `%`-formatting (`LOGGER.debug("Loaded %d places", count)`) — never f-strings inside `LOGGER.*()`. Use `LOGGER.exception(...)` instead of logging exception strings manually.
- **Entities & flows:** inherit from `CoordinatorEntity`, keep `unique_id` stable (never put localized names in IDs), use `_attr_has_entity_name = True` with translation keys in [`strings.json`](custom_components/elektronny_gorod/strings.json) and [`translations/{ru,en}.json`](custom_components/elektronny_gorod/translations/), and only bump config-entry `VERSION` with a corresponding `async_migrate_entry` step.
- **Commits:** use Conventional Commits (`feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `chore:`). Keep one logical change per PR.

## Security and Privacy Rules

- **Zero secret logging:** never log `access_token`, `refresh_token`, `Authorization` / `Bearer` headers, passwords, SMS codes, full `entry.data`, or invite / temporary-access links at any log level.
- **Run the secret-log scanner before committing:**
  ```bash
  bash .agents/hooks/check-secret-logs.sh
  ```
- **No real PII or live operator calls in tests/docs:** use synthetic placeholders only; never hit `myhome.proptech.ru` from automated tests and never commit `.env` files, HAR captures, or APKs.
- **Never bypass hooks:** do not use `--no-verify` or disable checks to force a green build.

## Pull Request and Review Process

1. Keep PRs focused on a single task and include tests covering the changed behavior (never "fix" a test to hide broken behavior).
2. Update relevant user and AIDD documentation in the same PR — see [`docs/project/project-map.md#maintenance-rules`](docs/project/project-map.md#maintenance-rules).
3. Run the local verification checks before opening a PR:
   - Test suites (`eg_pytest`, plus `frontend/` and `website/` if touched)
   - `bash .agents/hooks/check-secret-logs.sh`
   - `bash .agents/hooks/check-audit-reconciliation.sh` (when updating `docs/audit/project-audit.md` or contracts)
   - `git diff --check`
4. Review and quality-gate criteria are documented in [`docs/aidd/quality-gates.md`](docs/aidd/quality-gates.md) and [`workflow.md`](workflow.md). For AI-agent contributions, follow [`docs/aidd/contributing.md`](docs/aidd/contributing.md) and [`AGENTS.md`](AGENTS.md).
