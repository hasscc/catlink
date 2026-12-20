"""Tests for read-only Feeder Pro support."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.catlink.devices.feeder import FeederDevice
from custom_components.catlink.devices.feeder_pro import FeederProDevice
from custom_components.catlink.devices.registry import create_device
from custom_components.catlink.entities.binary import CatlinkBinarySensorEntity
from custom_components.catlink.entities.sensor import CatlinkMassSensorEntity, CatlinkSensorEntity


@pytest.fixture
def feeder_pro():
    """Create a Feeder Pro with an offline account stub."""
    coordinator = MagicMock()
    coordinator.account.request = AsyncMock()
    coordinator.account.get_config.return_value = "g"
    device = create_device(
        {
            "id": "feeder-pro-test",
            "mac": "00:00:00:00:00:01",
            "deviceName": "Test Feeder Pro",
            "deviceType": "FEEDER_PRO",
            "model": "Feeder Pro",
        },
        coordinator,
    )
    device.logs = []
    return device


def test_registry_uses_separate_device_class(feeder_pro):
    """Pro devices must not inherit the regular feeder's controls."""
    assert isinstance(feeder_pro, FeederProDevice)
    assert not isinstance(feeder_pro, FeederDevice)
    assert feeder_pro.hass_button == {}
    assert feeder_pro.hass_switch == {}
    assert feeder_pro.hass_select == {}
    assert not getattr(feeder_pro, "hass_number", {})


@pytest.mark.parametrize("wrapped", [False, True])
async def test_detail_response(feeder_pro, wrapped):
    """Accept both direct details and the deviceInfo wrapper."""
    detail = {
        "foodOutStatus": "IDLE",
        "weight": 42.5,
        "online": True,
        "currentErrorMessage": "",
        "keyLockStatus": True,
    }
    feeder_pro.account.request.return_value = {
        "returnCode": 0,
        "data": {"deviceInfo": detail} if wrapped else detail,
    }
    listener = MagicMock()
    feeder_pro.listeners["test"] = listener

    assert await feeder_pro.update_device_detail() == detail
    feeder_pro.account.request.assert_awaited_once_with(
        "token/device/feederpro/detail", {"deviceId": "feeder-pro-test"}
    )
    listener.assert_called_once_with()
    assert feeder_pro.state == "IDLE"
    assert feeder_pro.weight == 42.5
    assert feeder_pro.online is True
    assert feeder_pro.state_attrs()["key_lock_status"] is True


@pytest.mark.parametrize("data", [None, [], "invalid", {"deviceInfo": None}])
async def test_missing_or_malformed_details(feeder_pro, data):
    """Missing details leave numeric values unknown without raising."""
    feeder_pro.account.request.return_value = {"returnCode": 0, "data": data}
    assert await feeder_pro.update_device_detail() == {}
    assert feeder_pro.state is None
    assert feeder_pro.weight is None
    assert feeder_pro.error is None


async def test_failed_detail_does_not_publish_error_payload(feeder_pro):
    """Business errors are not interpreted as device details."""
    feeder_pro.account.request.return_value = {
        "returnCode": 1002,
        "data": {"weight": 12},
    }
    assert await feeder_pro.update_device_detail() == {}


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0, 0.0), ("2.5", 2.5), (None, None), ("", None), (True, None), ("NaN", None)],
)
def test_weight_values(feeder_pro, value, expected):
    """Keep zero weight and reject values unsuitable for a numeric sensor."""
    feeder_pro.detail = {"weight": value}
    assert feeder_pro.weight == expected


@pytest.mark.parametrize(
    ("detail", "listed", "expected"),
    [
        ({"online": False}, {"onlineStatus": True}, False),
        ({"online": True}, {}, True),
        ({}, {"onlineStatus": True}, True),
        ({}, {"onlineStatus": False}, False),
        ({}, {"online": True}, True),
        ({"online": None}, {"onlineStatus": "ONLINE"}, True),
        ({"onlineStatus": "OFFLINE"}, {"online": True}, False),
        ({}, {}, None),
    ],
)
def test_online_status(feeder_pro, detail, listed, expected):
    """A definite detail status takes precedence over list fallbacks."""
    feeder_pro.detail = detail
    feeder_pro.data.update(listed)
    assert feeder_pro.online is expected


async def test_feeding_records(feeder_pro):
    """Read only the Pro log endpoint and preserve event attributes."""
    record = {"time": "10:00", "event": "Fed", "firstSection": "1 portion"}
    feeder_pro.account.request.return_value = {
        "returnCode": 0,
        "data": {"feederLogTop5": [record, None, "invalid"]},
    }
    assert await feeder_pro.update_logs() == [record]
    feeder_pro.account.request.assert_awaited_once_with(
        "token/device/feederpro/stats/log/top5", {"deviceId": "feeder-pro-test"}
    )
    assert feeder_pro.last_log == "10:00 Fed 1 portion"
    assert feeder_pro.last_log_attrs()["logs"] == [record]


@pytest.mark.parametrize("data", [None, {}, {"feederLogTop5": None}, {"feederLogTop5": {}}])
async def test_empty_or_malformed_records(feeder_pro, data):
    """No records is a normal result and does not crash the log coordinator."""
    feeder_pro.account.request.return_value = {"returnCode": 0, "data": data}
    assert await feeder_pro.update_logs() == []
    assert feeder_pro.last_log is None


async def test_failed_logs_do_not_publish_error_payload(feeder_pro):
    """Ignore log-shaped data in an unsuccessful response."""
    feeder_pro.account.request.return_value = {
        "returnCode": 1002,
        "data": {"feederLogTop5": [{"event": "Ignored"}]},
    }
    assert await feeder_pro.update_logs() == []


def test_entities_read_updated_values(feeder_pro):
    """Use the existing entity classes and keep values current across polls."""
    weight = CatlinkSensorEntity("weight", feeder_pro, feeder_pro.hass_sensor["weight"])
    online = CatlinkBinarySensorEntity(
        "online", feeder_pro, feeder_pro.hass_binary_sensor["online"]
    )
    feeder_pro.detail = {"weight": 35, "online": True}
    weight.update()
    online.update()
    assert weight.state == 35
    assert online.is_on is True
    feeder_pro.detail = {"weight": 0, "online": False}
    weight.update()
    online.update()
    assert weight.state == 0
    assert online.is_on is False


async def test_initialization_starts_read_only_polling(feeder_pro):
    """Initialize details and the existing log coordinator without controls."""
    feeder_pro.account.request.return_value = {"returnCode": 0, "data": {}}
    feeder_pro._async_init_logs = AsyncMock()
    await feeder_pro.async_init()
    feeder_pro._async_init_logs.assert_awaited_once_with()
    feeder_pro.account.request.assert_awaited_once_with(
        "token/device/feederpro/detail", {"deviceId": "feeder-pro-test"}
    )


@pytest.mark.parametrize(("metric", "expected"), [
    (True, "20:03 Cat ate 44s 2 g"),
    (False, "20:03 Cat ate 44s 0.07oz"),
])
def test_log_respects_mass_unit_preference(feeder_pro, metric, expected):
    """Only convert explicitly labelled masses; preserve raw attributes."""
    feeder_pro.account.hass.config.units.is_metric = metric
    record = {"time": "20:03", "event": "Cat ate", "firstSection": "44s", "secondSection": "0.07oz"}
    feeder_pro.logs = [record]
    assert feeder_pro.last_log == expected
    assert feeder_pro.last_log_attrs()["logs"] == [record]


def test_feeder_entity_ids_use_platform_domain(feeder_pro):
    """HA's enforced platform prefix must not change existing unique IDs."""
    sensor = CatlinkSensorEntity("weight", feeder_pro, feeder_pro.hass_sensor["weight"])
    binary = CatlinkBinarySensorEntity("online", feeder_pro, feeder_pro.hass_binary_sensor["online"])
    assert sensor.entity_id.startswith("sensor.feeder_pro_")
    assert binary.entity_id.startswith("binary_sensor.feeder_pro_")
    assert sensor.unique_id == "FEEDER_PRO_00:00:00:00:00:01-weight"


def test_audited_detail_monitoring(feeder_pro):
    """Model the observed field types with synthetic non-identifying values."""
    feeder_pro.detail = {
        "keyLockStatus": False,
        "nightModeFlag": False,
        "allTimingToggle": True,
        "desiccantCountdown": 29,
        "autoFillNum": 1,
        "maxFoodOutNumber": 15,
        "weightOfUnit": 10,
        "foodLimitInTimingModel": 100,
        "timingFoodOutNum": 3,
        "batteryStatus": 2,
        "currentModel": 0,
        "currentErrorType": "NONE",
        "deviceErrorList": [],
        "timings": [{"hour": "08", "min": "00", "num": 1,
                     "weekInfo": "synthetic", "id": "ignored"}],
    }
    assert feeder_pro.child_lock is False
    assert feeder_pro.night_mode is False
    assert feeder_pro.schedules_enabled is True
    assert feeder_pro.desiccant_days_remaining == 29
    assert feeder_pro.smart_refill_setting == 1
    assert feeder_pro.maximum_daily_setting == 15
    assert feeder_pro.serving_calibration == 10
    assert feeder_pro.scheduled_dispensing_limit == 100
    assert feeder_pro.scheduled_servings_setting == 3
    assert feeder_pro.error == "No error reported"
    assert feeder_pro.state_attrs()["battery_status_code"] == 2
    assert feeder_pro.state_attrs()["feeding_mode_code"] == 0
    assert feeder_pro.schedule_attrs()["timings"] == [
        {"hour": "08", "min": "00", "num": 1, "weekInfo": "synthetic"}
    ]


def test_audited_detail_missing_fields(feeder_pro):
    feeder_pro.detail = {"keyLockStatus": "false", "desiccantCountdown": True}
    assert feeder_pro.child_lock is None
    assert feeder_pro.night_mode is None
    assert feeder_pro.schedules_enabled is None
    assert feeder_pro.desiccant_days_remaining is None
    assert feeder_pro.serving_calibration is None
    assert feeder_pro.error is None
    assert feeder_pro.schedule_attrs()["timings"] is None
    sensor = CatlinkBinarySensorEntity("child_lock", feeder_pro, feeder_pro.hass_binary_sensor["child_lock"])
    sensor.update()
    assert sensor.is_on is None
    assert sensor.state is None
    feeder_pro.detail["keyLockStatus"] = False
    sensor.update()
    assert sensor.is_on is False
    assert sensor.state == "off"


def test_audited_detail_conflicting_error(feeder_pro):
    feeder_pro.detail = {"currentErrorType": "NONE", "deviceErrorList": ["UNKNOWN"]}
    assert feeder_pro.error is None
    feeder_pro.detail = {"currentErrorType": "MOTOR_ERROR"}
    assert feeder_pro.error == "MOTOR_ERROR"


@pytest.mark.parametrize(("unit", "raw", "expected"), [
    ("g", "16", 16.0),
    ("oz", "0.56", 15.87573295),
    ("unverified", "0.56", None),
    ("invalid", "0.56", None),
    ("oz", "0", 0.0),
    ("g", "-1", None),
])
def test_weight_source_unit(feeder_pro, unit, raw, expected):
    feeder_pro.account.get_config.return_value = unit
    feeder_pro.detail = {"weight": raw}
    assert feeder_pro.weight == (pytest.approx(expected) if expected is not None else None)
    if float(raw) >= 0:
        assert feeder_pro.weight_attrs()["raw_api_weight"] == float(raw)
    native = CatlinkMassSensorEntity("weight", feeder_pro, feeder_pro.hass_sensor["weight"])
    assert native.native_value == (pytest.approx(expected) if expected is not None else None)
    assert native.unique_id == "FEEDER_PRO_00:00:00:00:00:01-weight"


def test_power_source_only_known_code(feeder_pro):
    feeder_pro.detail = {"feederproPowerModel": "MAIN_POWER",
                         "indicatorLightStatus": "CLOSE", "batteryStatus": 2}
    assert feeder_pro.power_source == "Mains"
    assert feeder_pro.state_attrs()["indicator_light_status"] == "CLOSE"
    assert feeder_pro.state_attrs()["battery_status_code"] == 2
    feeder_pro.detail["feederproPowerModel"] = "UNVERIFIED_CODE"
    assert feeder_pro.power_source is None


@pytest.fixture
def controlled_feeder(feeder_pro):
    feeder_pro.data["model"] = "Standard_Edition"
    feeder_pro.account.get_config.side_effect = lambda key, default=None: (
        True if key == "feeder_pro_experimental_controls" else "oz"
    )
    feeder_pro.detail = {"online": True, "currentModel": 0, "keyLockStatus": False,
                         "allTimingToggle": True, "autoFillNum": 1,
                         "maxFoodOutNumber": 15, "foodBalanceLimit": "10"}
    feeder_pro.update_device_detail = AsyncMock(return_value=feeder_pro.detail)
    feeder_pro.account.request.return_value = {"returnCode": 0, "success": True}
    return feeder_pro


def test_controls_explicit_opt_in(controlled_feeder):
    assert "feed" in controlled_feeder.hass_button
    assert controlled_feeder.feeding_mode == "Smart"
    controlled_feeder.account.get_config.side_effect = None
    controlled_feeder.account.get_config.return_value = False
    assert controlled_feeder.hass_button == {}
    assert controlled_feeder.hass_select == {}


async def test_manual_dispense_single_post(controlled_feeder):
    await controlled_feeder.dispense()
    controlled_feeder.account.request.assert_awaited_once_with(
        "token/device/feederpro/v2/foodOut",
        {"deviceId": "feeder-pro-test", "foodOutNum": "1"},
        "POST", _retry_auth=False, allow_redirects=False,
    )


async def test_control_error_and_ambiguous_reply_no_replay(controlled_feeder):
    from homeassistant.exceptions import HomeAssistantError
    controlled_feeder.account.request.return_value = {}
    with pytest.raises(HomeAssistantError, match="outcome unknown"):
        await controlled_feeder.dispense()
    controlled_feeder.account.request.assert_awaited_once()


async def test_smart_setting_preserves_other_fields(controlled_feeder):
    async def request(*args, **kwargs):
        controlled_feeder.detail["maxFoodOutNumber"] = 20
        return {"returnCode": 0, "success": True}
    controlled_feeder.account.request.side_effect = request
    await controlled_feeder.set_smart_parameter("maxFood", 20)
    controlled_feeder.account.request.assert_awaited_once_with(
        "token/device/feederpro/switchMode/v2",
        {"deviceId": "feeder-pro-test", "feederproRunMode": "00",
         "maxFood": "20", "foodOutCount": "1", "foodBalance": "10"},
        "POST", _retry_auth=False, allow_redirects=False,
    )


async def test_lock_readback_mismatch_is_failure(controlled_feeder):
    from homeassistant.exceptions import HomeAssistantError
    with pytest.raises(HomeAssistantError, match="read-back"):
        await controlled_feeder.set_boolean("child_lock", "keyLock/setting", "lockStatus", True)
    controlled_feeder.account.request.assert_awaited_once()


async def test_schedule_add_daily(controlled_feeder):
    row = {"id": "test-slot", "hour": "08", "min": "30", "num": 1,
           "repeat": "1,2,3,4,5,6,7", "enable": True}
    controlled_feeder._read_timings = AsyncMock(side_effect=[[], [row]])
    await controlled_feeder.change_schedule("add", "08:30", servings=1)
    controlled_feeder.account.request.assert_awaited_once_with(
        "token/device/feederpro/addTiming/v2",
        {"deviceId": "feeder-pro-test", "timingSetting": "08:30-1-1,2,3,4,5,6,7"},
        "POST", _retry_auth=False, allow_redirects=False,
    )


async def test_schedule_edit_preserves_repeat(controlled_feeder):
    row = {"id": "test-slot", "hour": "08", "min": "30", "num": 1,
           "repeat": "2,4,6", "enable": True}
    controlled_feeder._read_timings = AsyncMock(side_effect=[
        [row], [{**row, "hour": "09", "num": 2}]
    ])
    await controlled_feeder.change_schedule("edit", "08:30", "09:30", 2)
    controlled_feeder.account.request.assert_awaited_once_with(
        "token/device/feederpro/updTiming/v2",
        {"deviceId": "feeder-pro-test", "timingId": "test-slot",
         "timingSetting": "09:30-2-2,4,6"},
        "POST", _retry_auth=False, allow_redirects=False,
    )


async def test_maintenance_requires_explicit_confirmation(controlled_feeder):
    from homeassistant.exceptions import HomeAssistantError
    with pytest.raises(HomeAssistantError, match="confirmation"):
        await controlled_feeder.maintenance("scale_zero", False)
    controlled_feeder.account.request.assert_not_awaited()


async def test_night_mode_readback(controlled_feeder):
    async def request(*args, **kwargs):
        controlled_feeder.detail.update(nightModeFlag=True, nightModeStartTime="22:00",
                                        nightModeEndTime="07:00")
        return {"returnCode": 0}
    controlled_feeder.account.request.side_effect = request
    await controlled_feeder.set_night_interval(True, "22:00", "07:00")
    controlled_feeder.account.request.assert_awaited_once_with(
        "token/device/feederpro/nightmode",
        {"deviceId": "feeder-pro-test", "switchFlag": "true", "startTime": "22:00", "endTime": "07:00"},
        "POST", _retry_auth=False, allow_redirects=False,
    )


@pytest.fixture
def notice_response():
    # Selected live response shape. No real device IDs or personal information.
    return {"returnCode": 0, "success": True, "data": {"noticeConfigs": [
        {"noticeItem": "FEEDERPRO_CAT_EAT", "noticeItemName": "Cat has eaten",
         "noticeSwitch": True, "disabled": False},
        {"noticeItem": "FEEDERPRO_MOTOR_ERROR", "noticeItemName": "Motor stalled",
         "noticeSwitch": True, "disabled": True},
        {"noticeItem": "FUTURE_NOTICE", "noticeItemName": "Future item",
         "noticeSwitch": False, "disabled": False},
    ]}}


async def test_notification_read_and_permissions(controlled_feeder, notice_response):
    controlled_feeder.account.request.return_value = notice_response
    await controlled_feeder.refresh_notice_configs()
    assert controlled_feeder.notice_state("FEEDERPRO_MOTOR_ERROR") is True
    assert "notice_FEEDERPRO_MOTOR_ERROR" in controlled_feeder.hass_binary_sensor
    assert "notice_FEEDERPRO_MOTOR_ERROR" not in controlled_feeder.hass_switch
    assert "notice_FUTURE_NOTICE" in controlled_feeder.hass_switch
    sensor = CatlinkBinarySensorEntity("notice_FEEDERPRO_MOTOR_ERROR", controlled_feeder,
                                      controlled_feeder.hass_binary_sensor["notice_FEEDERPRO_MOTOR_ERROR"])
    sensor.update()
    assert sensor.is_on is True
    assert sensor._attr_extra_state_attributes["disabled"] is True
    await controlled_feeder.refresh_notice_configs()
    controlled_feeder.account.request.assert_awaited_once()


async def test_disabled_notice_never_written(controlled_feeder, notice_response):
    from homeassistant.exceptions import HomeAssistantError
    controlled_feeder.account.request.return_value = notice_response
    with pytest.raises(HomeAssistantError, match="disabled"):
        await controlled_feeder.set_notice("FEEDERPRO_MOTOR_ERROR", False)
    controlled_feeder.account.request.assert_awaited_once_with(
        "token/device/feederpro/noticeConfig/list", {"deviceId": "feeder-pro-test"},
        "GET", _retry_auth=False, allow_redirects=False,
    )


async def test_notification_write_and_readback(controlled_feeder, notice_response):
    from copy import deepcopy
    changed = deepcopy(notice_response)
    changed["data"]["noticeConfigs"][0]["noticeSwitch"] = False
    controlled_feeder.account.request.side_effect = [
        notice_response, {"returnCode": 0}, changed,
    ]
    await controlled_feeder.set_notice("FEEDERPRO_CAT_EAT", False)
    assert controlled_feeder.notice_state("FEEDERPRO_CAT_EAT") is False
    assert controlled_feeder.account.request.await_count == 3
    assert controlled_feeder.account.request.await_args_list[1].args == (
        "token/device/feederpro/noticeConfig/set",
        {"deviceId": "feeder-pro-test", "noticeItem": "FEEDERPRO_CAT_EAT", "noticeSwitch": "false"},
        "POST",
    )
    assert controlled_feeder.account.request.await_args_list[1].kwargs["_retry_auth"] is False


async def test_notice_failure_invalidates_permissions(controlled_feeder, notice_response):
    controlled_feeder.account.request.side_effect = [notice_response, {}]
    await controlled_feeder.refresh_notice_configs()
    controlled_feeder._notice_refresh_at = 0
    await controlled_feeder.refresh_notice_configs()
    assert controlled_feeder.notice_state("FEEDERPRO_CAT_EAT") is None
    assert not controlled_feeder.notice_writable("FEEDERPRO_CAT_EAT")
    assert "notice_FEEDERPRO_CAT_EAT" in controlled_feeder.hass_binary_sensor
    assert "notice_FEEDERPRO_CAT_EAT" not in controlled_feeder.hass_switch


@pytest.mark.parametrize("raw", [None, "AUTO_INDUCTION", "UNVERIFIED_CODE"])
def test_indicator_unknown_not_on(controlled_feeder, raw):
    controlled_feeder.detail["indicatorLightStatus"] = raw
    assert controlled_feeder.indicator_light is None


async def test_indicator_uses_distinct_codes(controlled_feeder):
    controlled_feeder.detail["indicatorLightStatus"] = "CLOSE"
    assert controlled_feeder.indicator_light == "Off"

    async def request(*args, **kwargs):
        status = args[1]["status"]
        controlled_feeder.detail["indicatorLightStatus"] = (
            "SYNTHETIC_ON_CODE" if status == "00" else "CLOSE"
        )
        return {"returnCode": 0}
    controlled_feeder.account.request.side_effect = request
    await controlled_feeder.set_indicator("On")
    assert controlled_feeder.indicator_light == "On"
    await controlled_feeder.set_indicator("Off")
    assert controlled_feeder.indicator_light == "Off"
    assert controlled_feeder.account.request.await_args_list[0].args[1]["status"] == "00"
    assert controlled_feeder.account.request.await_args_list[1].args[1]["status"] == "02"
    assert all(call.args[0] == "token/device/feederpro/light/indicator/setting"
               and call.kwargs["_retry_auth"] is False
               for call in controlled_feeder.account.request.await_args_list)


def test_food_intake_is_not_daily_mass(controlled_feeder):
    controlled_feeder.detail["totalFoodIntake"] = "0.00"
    controlled_feeder.logs = [{"type": "FOOD_OUT", "event": "Manual feeding",
                              "firstSection": "1 portions", "petId": "0"}]
    assert controlled_feeder.reported_food_intake == "0.00"
    assert "unit" not in controlled_feeder.hass_sensor["reported_food_intake"]
    assert controlled_feeder.reported_food_intake_attrs()["period_verified"] is False
    assert controlled_feeder.last_event_type == "FOOD_OUT"



def test_indicator_light_entity_opt_in(controlled_feeder):
    from homeassistant.components.light import ColorMode
    from custom_components.catlink.entities.light import CatlinkLightEntity

    light = CatlinkLightEntity("indicator_light", controlled_feeder,
                               controlled_feeder.hass_light["indicator_light"])
    assert light.entity_id.startswith("light.feeder_pro_")
    assert light.supported_color_modes == {ColorMode.ONOFF}
    assert light.is_on is None
    assert light.state is None
    controlled_feeder.detail["indicatorLightStatus"] = "CLOSE"
    assert light.is_on is False
    assert light.state == "off"
    assert controlled_feeder.hass_select["indicator_light"]
    controlled_feeder.account.get_config.side_effect = None
    controlled_feeder.account.get_config.return_value = False
    assert controlled_feeder.hass_light == {}


async def test_indicator_light_entity_commands(controlled_feeder):
    from custom_components.catlink.entities.light import CatlinkLightEntity

    controlled_feeder.detail["indicatorLightStatus"] = "CLOSE"

    async def request(*args, **kwargs):
        controlled_feeder.detail["indicatorLightStatus"] = (
            "SYNTHETIC_ON_CODE" if args[1]["status"] == "00" else "CLOSE"
        )
        return {"returnCode": 0}

    controlled_feeder.account.request.side_effect = request
    light = CatlinkLightEntity("indicator_light", controlled_feeder,
                               controlled_feeder.hass_light["indicator_light"])
    await light.async_turn_on()
    assert light.is_on is True
    assert light.state == "on"
    await light.async_turn_off()
    assert light.is_on is False
    assert light.state == "off"
    calls = controlled_feeder.account.request.await_args_list
    assert [call.args[1]["status"] for call in calls] == ["00", "02"]
    assert all(call.kwargs["_retry_auth"] is False for call in calls)
