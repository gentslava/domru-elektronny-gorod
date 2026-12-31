"""Tests for D2.3 multi-place camera catalog, ranking, visibility, and partial failures."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from myhome_bridge.catalog import OperatorCameraCatalog
from myhome_bridge.frigate import FrigateCameraEntry, render_frigate_yaml
from myhome_bridge.onboarding import OperatorAccountService

from ._operator_simulator import open_onboarding_env


def _place_entry(pid: int, op_id: int, sub_id: str, acc_id: str, name: str) -> dict[str, Any]:
    return {
        "subscriber": {"id": sub_id, "accountId": acc_id, "name": name},
        "place": {"id": pid, "address": f"Street {pid}", "operatorId": op_id},
    }


_NEIGHBOR_101_ENTITIES = [
    {
        "externalCameraId": "9003",
        "accessControlId": 77,
        "name": "Neighbor 101",
        "allowVideo": True,
        "serviceActivated": True,
        "videoDownloadAvailable": True,
    },
    {
        "externalCameraId": "9004",
        "accessControlId": 55,
        "name": "Hidden Neighbor 101",
        "allowVideo": True,
        "serviceActivated": True,
    },
    {
        "externalCameraId": "9005",
        "accessControlId": 88,
        "name": "Inactive Neighbor",
        "allowVideo": True,
        "serviceActivated": False,
    },
]


def _place_101_payload() -> dict[str, Any]:
    return {
        "screens": {
            "screens": [
                {"type": "PUBLIC_CAMERAS", "hidden": [{"id": "9002"}]},
                {"type": "ACCESS_CONTROLS", "hidden": [{"id": "29"}]},
                {
                    "type": "NEIGHBOR_CAMERAS",
                    "hidden": [{"id": "55", "type": "NEIGHBORING_ENTRANCE"}],
                },
            ]
        },
        "accesscontrols": {
            "data": [
                {
                    "id": 9,
                    "name": "Hidden AC 101",
                    "entrances": [{"id": 29, "name": "Hidden Ent", "externalCameraId": "9007"}],
                }
            ]
        },
        "sections": {
            "sections": [{"type": "ACCESS_CONTROL_CAMERA", "entities": _NEIGHBOR_101_ENTITIES}]
        },
        "cameras": {"data": [{"id": "9006", "name": "Private\r\nCam\x00101"}]},
        "public_cameras": {
            "data": [{"id": "9001", "name": "Courtyard 101"}, {"id": "9002", "name": "Hidden 101"}]
        },
    }


def _place_202_payload() -> dict[str, Any]:
    return {
        "screens": {"screens": []},
        "accesscontrols": {
            "data": [
                {
                    "id": 10,
                    "name": "Door AC 202",
                    "entrances": [{"id": 20, "name": "Entrance 202", "externalCameraId": "9001"}],
                }
            ]
        },
        "sections": {"sections": []},
        "cameras": {"data": [{"id": "9007", "name": "Visible Place 202"}]},
        "public_cameras": {"data": [{"id": "9002", "name": "Visible Public 202"}]},
    }


def _configure_two_place_scenario(sim: Any, token: str, order: tuple[int, int]) -> None:
    p_defs = {
        101: _place_entry(101, 1, "SUB-M", "ACC-M", "Multi User"),
        202: _place_entry(202, 23, "SUB-M", "ACC-M", "Multi User"),
    }
    sim.state.tokens[token] = [p_defs[order[0]], p_defs[order[1]]]
    sim.state.place_data["101"] = _place_101_payload()
    sim.state.place_data["202"] = _place_202_payload()


def _assert_single_per_place_http(sim: Any) -> None:
    assert sim.state.video_requests == []
    counts = Counter(path for path, _, _ in sim.state.requests)
    assert counts["/rest/v3/subscriber-places"] == 1
    for pid in ("101", "202"):
        assert counts[f"/rest/v1/places/{pid}/accesscontrols"] == 1
        assert counts[f"/rest/v1/places/{pid}/cameras"] == 1
        assert counts[f"/rest/v2/places/{pid}/public/cameras"] == 1
        assert counts[f"/rest/v1/places/{pid}/screen-sections"] == 1
        screens_path = f"/api/mh-customer/mobile/v1/customers/places/{pid}/settings/screens"
        assert counts[screens_path] == 1
    for pid, _kind, ua in sim.state.place_ua_history:
        assert ua.endswith(f" | {pid}")


@pytest.mark.asyncio
@pytest.mark.parametrize("order", [(101, 202), (202, 101)])
async def test_multi_place_orders_membership_and_visibility(
    tmp_path: Path, order: tuple[int, int]
) -> None:
    async with open_onboarding_env(tmp_path) as (sim, _storage, _session, svc):
        _configure_two_place_scenario(sim, "tok-multi", order)
        await svc.start_login(access_token="tok-multi")
        catalog = OperatorCameraCatalog()
        sim.state.requests.clear()
        sim.state.place_ua_history.clear()

        res = await catalog.async_refresh(
            svc.build_account_client(), expected_account_id="ACC-M", expected_subscriber_id="SUB-M"
        )
        assert not res.partial_failure
        _assert_single_per_place_http(sim)

        cams = {c.camera_id: c for c in res.cameras}
        assert set(cams) == {"9001", "9002", "9003", "9006", "9007"}
        assert cams["9001"].source == "intercom" and cams["9001"].primary_place_id == "202"
        m_101 = {m.camera_id: m for m in catalog.cameras_for_place("101")}
        m_202 = {m.camera_id: m for m in catalog.cameras_for_place("202")}
        assert m_101["9001"].source == "public" and m_101["9001"].entrance_id is None
        assert m_202["9001"].source == "intercom" and m_202["9001"].entrance_id == "20"
        assert m_202["9001"].access_control_id == "10"
        assert "9002" not in m_101 and "9002" in m_202
        assert "9007" not in m_101 and "9007" in m_202
        assert "9004" not in m_101 and "9005" not in m_101
        assert m_101["9003"].archive is True and m_101["9003"].neighbor_access_control_id == "77"
        assert cams["9006"].name == "Private Cam 101"


def test_frigate_yaml_sanitizes_control_chars_and_auto_audio() -> None:
    yaml_out = render_frigate_yaml(
        [
            FrigateCameraEntry(
                camera_id="9006",
                name="Bad\r\n  trusted_proxies:\n\x00  - 0.0.0.0",
                stream_name="mhb_x_9006",
                rtsp_url="rtsp://127.0.0.1:8554/mhb_x_9006",
                has_audio=None,
            )
        ]
    )
    assert "\x00" not in yaml_out
    assert "\n  trusted_proxies:" not in yaml_out
    assert "# audio: auto-detected when stream active" in yaml_out


@pytest.mark.asyncio
async def test_confirmed_loss_vs_temporary_failure(tmp_path: Path) -> None:
    async with open_onboarding_env(tmp_path) as (sim, _storage, _session, svc):
        _configure_two_place_scenario(sim, "tok-loss", (101, 202))
        await svc.start_login(access_token="tok-loss")
        client = svc.build_account_client()
        catalog = OperatorCameraCatalog()
        res1 = await catalog.async_refresh(
            client, expected_account_id="ACC-M", expected_subscriber_id="SUB-M"
        )
        assert "9001" in {c.camera_id for c in res1.cameras}

        # Drop 9001 from 202 cleanly -> remains via 101.
        sim.state.place_data["202"]["accesscontrols"] = {"data": []}
        res2 = await catalog.async_refresh(
            client, expected_account_id="ACC-M", expected_subscriber_id="SUB-M"
        )
        assert {c.camera_id: c for c in res2.cameras}["9001"].primary_place_id == "101"

        # Temporary 503 on 101 public_cameras must preserve 9001.
        sim.state.place_faults[("101", "public_cameras")] = (503, {"error": "temp"})
        with patch("myhome_core.http._GET_RETRY_DELAYS", ()):
            res3 = await catalog.async_refresh(
                client, expected_account_id="ACC-M", expected_subscriber_id="SUB-M"
            )
        assert res3.partial_failure is True and "101" in res3.failed_places
        assert "9001" in {c.camera_id for c in res3.cameras}
        assert "9001" not in res3.removed_camera_ids

        # Confirmed empty 200 on 101 removes last access to 9001.
        sim.state.place_data["101"]["public_cameras"] = {"data": []}
        res4 = await catalog.async_refresh(
            client, expected_account_id="ACC-M", expected_subscriber_id="SUB-M"
        )
        assert not res4.partial_failure and "9001" in res4.removed_camera_ids


@pytest.mark.asyncio
async def test_same_camera_id_isolated_across_accounts(tmp_path: Path) -> None:
    async with open_onboarding_env(tmp_path) as (sim, _storage, _session, svc):
        _configure_two_place_scenario(sim, "tok-acc1", (101, 202))
        await svc.start_login(access_token="tok-acc1")
        catalog = OperatorCameraCatalog()
        await catalog.async_refresh(
            svc.build_account_client(), expected_account_id="ACC-M", expected_subscriber_id="SUB-M"
        )
        assert isinstance(svc, OperatorAccountService)
        await svc.disconnect_account()

        sim.state.tokens["tok-acc2"] = [_place_entry(303, 1, "SUB-O", "ACC-O", "Other User")]
        sim.state.place_data["303"] = {
            "screens": {"screens": []},
            "accesscontrols": {"data": []},
            "sections": {"sections": []},
            "cameras": {"data": [{"id": "9006", "name": "Other Account 9006"}]},
            "public_cameras": {"data": []},
        }
        await svc.start_login(access_token="tok-acc2")
        res = await catalog.async_refresh(
            svc.build_account_client(), expected_account_id="ACC-O", expected_subscriber_id="SUB-O"
        )
        cams = {c.camera_id: c for c in res.cameras}
        assert list(cams) == ["9006"] and cams["9006"].primary_place_id == "303"
        assert len(cams["9006"].memberships) == 1


def _ha_01_place_101() -> dict[str, Any]:
    return {
        "screens": {
            "screens": [
                {"type": "PUBLIC_CAMERAS", "hidden": [{"id": "9001"}]},
                {"type": "ACCESS_CONTROLS", "hidden": [{"id": "29"}]},
            ]
        },
        "accesscontrols": {
            "data": [{"id": 9, "entrances": [{"id": 29, "externalCameraId": "9008"}]}]
        },
        "sections": {
            "sections": [
                {
                    "type": "ACCESS_CONTROL_CAMERA",
                    "entities": [
                        {
                            "externalCameraId": "9001",
                            "accessControlId": 77,
                            "name": "Neighbor 9001",
                            "allowVideo": True,
                            "serviceActivated": True,
                        }
                    ],
                }
            ]
        },
        "cameras": {"data": []},
        "public_cameras": {
            "data": [
                {"id": "9001", "name": "Hidden Public"},
                {"id": "9008", "name": "Public 9008"},
            ]
        },
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("order", [(101, 202), (202, 101)])
async def test_ha_d23_01_local_rank_hides_lower_duplicate_across_orders(
    tmp_path: Path, order: tuple[int, int]
) -> None:
    async with open_onboarding_env(tmp_path) as (sim, _storage, _session, svc):
        p_defs = {
            101: _place_entry(101, 1, "SUB-H", "ACC-H", "Hidden Rank User"),
            202: _place_entry(202, 23, "SUB-H", "ACC-H", "Hidden Rank User"),
        }
        sim.state.tokens["tok-hr"] = [p_defs[order[0]], p_defs[order[1]]]
        sim.state.place_data["101"] = _ha_01_place_101()
        sim.state.place_data["202"] = {
            "screens": {"screens": []},
            "accesscontrols": {"data": []},
            "sections": {"sections": []},
            "cameras": {"data": []},
            "public_cameras": {"data": [{"id": "9001", "name": "Visible 9001 on 202"}]},
        }
        await svc.start_login(access_token="tok-hr")
        cat = OperatorCameraCatalog()
        client = svc.build_account_client()
        res = await cat.async_refresh(
            client, expected_account_id="ACC-H", expected_subscriber_id="SUB-H"
        )
        m_101 = {m.camera_id: m for m in cat.cameras_for_place("101")}
        m_202 = {m.camera_id: m for m in cat.cameras_for_place("202")}
        assert "9001" not in m_101 and "9008" not in m_101
        assert m_202["9001"].source == "public" and not res.partial_failure
        assert [c.camera_id for c in res.cameras] == ["9001"]

        # Partial failure on neighbor source keeps hidden public winner intact at 101.
        sim.state.place_faults[("101", "sections")] = (503, {"error": "temp"})
        with patch("myhome_core.http._GET_RETRY_DELAYS", ()):
            res2 = await cat.async_refresh(
                client, expected_account_id="ACC-H", expected_subscriber_id="SUB-H"
            )
        assert res2.partial_failure
        assert "9001" not in {m.camera_id for m in cat.cameras_for_place("101")}
        assert "9001" in {m.camera_id for m in cat.cameras_for_place("202")}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("raw_addr", "raw_name", "expected"),
    [
        ({"visibleAddress": "ул.\r\nЛенина, 1", "groupName": "Дом"}, None, "ул. Ленина, 1"),
        ({}, "Запасное имя", "Запасное имя"),
        ({"visibleAddress": ""}, None, "Place 101"),
        (None, None, "Place 101"),
        ("Plain Fixture St 101", None, "Plain Fixture St 101"),
    ],
)
async def test_ha_d23_03_structured_visible_address_and_fallbacks(
    tmp_path: Path, raw_addr: Any, raw_name: Any, expected: str
) -> None:
    async with open_onboarding_env(tmp_path) as (sim, storage, _session, svc):
        step = await svc.start_login(phone="9990000001")
        assert step.flow_id is not None
        await svc.submit_password(step.flow_id, "ntk-pass-1")
        assert storage.state.account is not None
        raw_place = sim.state.tokens[storage.state.account.access_token][0]["place"]
        raw_place["address"] = raw_addr
        if raw_name is not None:
            raw_place["name"] = raw_name
        sim.state.place_data["101"] = {
            "screens": {"screens": []},
            "accesscontrols": {"data": []},
            "sections": {"sections": []},
            "cameras": {"data": [{"id": "9001", "name": "Cam 9001"}]},
            "public_cameras": {"data": []},
        }
        cat = OperatorCameraCatalog()
        await cat.async_refresh(
            svc.build_account_client(),
            expected_account_id=storage.state.account.account_id,
            expected_subscriber_id=storage.state.account.subscriber_id,
        )
        assert cat.list_places()[0].address == expected
        assert cat.cameras_for_place("101")[0].place_address == expected
