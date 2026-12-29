"""Tests for NTK & Dom.ru onboarding flows, retries, refusals, and fallback token login."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

import pytest

from myhome_bridge.account import OnboardingError, map_auth_exception

from ._operator_simulator import open_onboarding_env


@pytest.mark.asyncio
async def test_password_flows_for_both_operators_and_wrong_password_retry(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async with open_onboarding_env(tmp_path) as (_sim, storage, _session, svc):
        with caplog.at_level(logging.DEBUG):
            step1 = await svc.start_login(phone="+7 (999) 000-00-01")
            assert step1.step == "password" and step1.flow_id is not None

            with pytest.raises(OnboardingError) as bad:
                await svc.submit_password(step1.flow_id, "wrong-secret-pw")
            assert bad.value.code == "invalid_password"
            assert storage.state.account is None
            assert svc.get_pending_snapshot() is not None

            done = await svc.submit_password(step1.flow_id, "ntk-pass-1")
            assert done.step == "done" and done.account is not None
            assert done.account.brand_hint == "ntk"
            assert done.account.operator_id == "1"
            assert done.account.subscriber_id == "SUB-NTK-1"

            # Contract number login stays untouched and Dom.ru operatorId>1 -> erth.
            await svc.disconnect_account()
            step_c = await svc.start_login(phone="1000001")
            assert step_c.flow_id is not None
            done_c = await svc.submit_password(step_c.flow_id, "ntk-contract-pass")
            assert done_c.account is not None and done_c.account.account_id == "ACC-NTK-C1"

            await svc.disconnect_account()
            step_domru = await svc.start_login(phone="8 999 000 00 02")
            assert step_domru.flow_id is not None
            done_domru = await svc.submit_password(step_domru.flow_id, "erth-pass-2")
            assert done_domru.account is not None
            assert done_domru.account.brand_hint == "erth"
            assert done_domru.account.operator_id == "23"

        for secret in ("wrong-secret-pw", "ntk-pass-1", "erth-pass-2", "sim-tok-", "sim-ref-"):
            assert secret not in caplog.text


@pytest.mark.asyncio
async def test_single_contract_307_nullable_fields_and_sms_retry(tmp_path: Path) -> None:
    async with open_onboarding_env(tmp_path) as (sim, storage, _session, svc):
        step = await svc.start_login(phone="8 (999) 000-00-03")
        assert step.step == "sms" and step.flow_id is not None
        sms_req_body = next(b for p, _, b in sim.state.requests if "/auth/v2/confirmation/" in p)
        assert "accountId" not in sms_req_body and "subscriberId" not in sms_req_body

        with pytest.raises(OnboardingError) as err:
            await svc.submit_sms(step.flow_id, "9999")
        assert err.value.code == "invalid_code"
        assert storage.state.account is None

        done = await svc.submit_sms(step.flow_id, "1111")
        assert done.step == "done" and done.account is not None
        assert done.account.account_id == "ACC-SINGLE-3"
        assert done.account.subscriber_id == "SUB-SINGLE-3"
        assert done.account.brand_hint == "ntk"


@pytest.mark.asyncio
async def test_multi_contract_300_invalid_choice_and_domru_sms(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async with open_onboarding_env(tmp_path) as (_sim, storage, _session, svc):
        with caplog.at_level(logging.DEBUG):
            step = await svc.start_login(phone="9990000004")
            assert step.step == "contract" and step.flow_id is not None
            assert [c.brand_hint for c in step.contracts] == ["ntk", "erth"]
            assert [c.to_dict()["key"] for c in step.contracts] == ["SUB-M1", "SUB-M2"]

            with pytest.raises(OnboardingError) as bad_choice:
                await svc.select_contract(step.flow_id, "unknown-key")
            assert bad_choice.value.code == "invalid_contract"

            sms_step = await svc.select_contract(step.flow_id, "SUB-M2")
            assert sms_step.step == "sms"

            done = await svc.submit_sms(step.flow_id, "2222")
            assert done.account is not None
            assert done.account.operator_id == "23"
            assert done.account.brand_hint == "erth"
            assert done.account.account_id == "ACC-M2"
            assert storage.state.account is not None
            assert storage.state.account.access_token not in caplog.text
            assert "2222" not in caplog.text


def _place_entry(sub_id: str, acc_id: str, name: str, place_id: int, op_id: int) -> dict[str, Any]:
    return {
        "subscriber": {"id": sub_id, "accountId": acc_id, "name": name},
        "place": {"id": place_id, "operatorId": op_id},
    }


@pytest.mark.asyncio
async def test_fallback_token_brand_inference_and_header_injection_guard(
    tmp_path: Path,
) -> None:
    tokens = {
        "tok-ntk": [_place_entry("S1", "A1", "N", 1, 1)],
        "tok-erth": [_place_entry("S2", "A2", "D", 2, 45)],
        "tok-mixed": [_place_entry("S3", "A3", "M", 3, 1), _place_entry("S3", "A3", "M", 4, 23)],
    }
    async with open_onboarding_env(tmp_path, tokens=tokens) as (_sim, storage, _session, svc):
        with pytest.raises(OnboardingError) as bad_tok:
            await svc.start_login(access_token="bad\r\ntoken")
        assert bad_tok.value.code == "invalid_token"

        r1 = await svc.start_login(access_token="  tok-ntk  ")
        assert r1.account is not None and r1.account.brand_hint == "ntk"
        assert r1.account.operator_id == "null"

        await svc.disconnect_account()
        r2 = await svc.start_login(access_token="tok-erth")
        assert r2.account is not None and r2.account.brand_hint == "erth"

        await svc.disconnect_account()
        r3 = await svc.start_login(access_token="tok-mixed")
        assert r3.account is not None and r3.account.brand_hint == "unknown"
        assert storage.state.account is not None and storage.state.account.brand_hint == "unknown"


@pytest.mark.asyncio
async def test_operator_refusals_waf_and_multi_subscriber_errors(tmp_path: Path) -> None:
    tokens = {
        "tok-multi-sub": [
            {
                "subscriber": {"id": "S1", "accountId": "A1", "name": "One"},
                "place": {"id": 1, "operatorId": 1},
            },
            {
                "subscriber": {"id": "S2", "accountId": "A2", "name": "Two"},
                "place": {"id": 2, "operatorId": 1},
            },
        ],
    }
    async with open_onboarding_env(tmp_path, tokens=tokens) as (sim, _storage, _session, svc):
        with pytest.raises(OnboardingError) as unreg:
            await svc.start_login(phone="9990000099")
        assert unreg.value.code == "unregistered"

        sim.state.waf_next = True
        with pytest.raises(OnboardingError) as waf:
            await svc.start_login(phone="9990000001")
        assert waf.value.code == "waf_blocked"

        sim.state.next_fault = (403, {"errorCode": "900", "errorMessage": "Ошибка\n оператора"})
        with pytest.raises(OnboardingError) as op_msg:
            await svc.start_login(phone="9990000001")
        assert (
            op_msg.value.code == "operator_message"
            and op_msg.value.message == "Ошибка оператора"
        )

        sim.state.next_fault = (503, {})
        with pytest.raises(OnboardingError) as planned:
            await svc.start_login(phone="9990000001")
        assert planned.value.code == "planned_work"

        with pytest.raises(OnboardingError) as multi:
            await svc.start_login(access_token="tok-multi-sub")
        assert multi.value.code == "unknown_account"


@pytest.mark.asyncio
async def test_pending_expiration_offline_and_step_guards(tmp_path: Path) -> None:
    async with open_onboarding_env(
        tmp_path, pending_ttl_sec=0.02
    ) as (sim, _storage, _session, svc):
        step = await svc.start_login(phone="9990000001")
        assert step.flow_id is not None
        with pytest.raises(OnboardingError) as wrong_step:
            await svc.submit_sms(step.flow_id, "1111")
        assert wrong_step.value.code == "invalid_step"
        with pytest.raises(OnboardingError) as empty_pw:
            await svc.submit_password(step.flow_id, "")
        assert empty_pw.value.code == "invalid_password"

        await asyncio.sleep(0.04)
        assert svc.get_pending_snapshot() is None

        step2 = await svc.start_login(phone="9990000001")
        assert step2.flow_id is not None
        await asyncio.sleep(0.04)
        with pytest.raises(OnboardingError) as expired:
            await svc.submit_password(step2.flow_id, "ntk-pass-1")
        assert expired.value.code == "flow_expired"

        await sim.stop()
        with pytest.raises(OnboardingError) as offline:
            await svc.start_login(phone="9990000001")
        assert offline.value.code == "cannot_connect"

        with pytest.raises(OnboardingError) as empty_login:
            await svc.start_login(phone="   ")
        assert empty_login.value.code == "invalid_login"
        with pytest.raises(OnboardingError) as bad_flow:
            await svc.submit_password("missing-flow", "pw")
        assert bad_flow.value.code == "flow_not_found"
        assert await svc.cancel_onboarding("missing-flow") is False


@pytest.mark.asyncio
async def test_empty_300_contracts_and_401_unauthorized_token_errors(tmp_path: Path) -> None:
    async with open_onboarding_env(tmp_path) as (sim, storage, _session, svc):
        # HA-D22-01: 300 [] must fail with no_contracts without leaving empty contract step.
        sim.state.next_fault = (300, [])
        with pytest.raises(OnboardingError) as empty_contracts:
            await svc.start_login(phone="9990000001")
        assert empty_contracts.value.code == "no_contracts"
        assert svc.get_pending_snapshot() is None
        assert storage.state.account is None

        # User can immediately start a new valid login right after no_contracts.
        step = await svc.start_login(phone="9990000001")
        assert step.step == "password" and step.flow_id is not None
        assert await svc.cancel_onboarding(step.flow_id) is True

        # HA-D22-02: 401 from /rest/v3/subscriber-places preserves "unauthorized".
        with pytest.raises(OnboardingError) as unauth:
            await svc.start_login(access_token="invalid-token-401")
        assert unauth.value.code == "unauthorized"
        assert storage.state.account is None

        # Unknown ValueError reasons still map to "unknown_status".
        assert map_auth_exception(ValueError("unexpected_custom_code")).code == "unknown_status"
