"""Feeder Pro monitoring and opt-in experimental controls."""

import asyncio
from math import isfinite
import re

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import UnitOfMass, UnitOfTime

from ..const import CONF_FEEDER_PRO_WEIGHT_SOURCE_UNIT
from .feeder_pro_controls import FeederProControls
from .feeder_pro_preferences import FeederProPreferences
from .base import Device
from .mixins.logs import LogsMixin


class FeederProDevice(FeederProPreferences, FeederProControls, LogsMixin, Device):
    """Feeder Pro status and recent feeding records."""

    def __init__(self, dat, coordinator, additional_config=None):
        super().__init__(dat, coordinator, additional_config)
        self._control_lock = asyncio.Lock()
        self._dispense_portions = 1
        self._init_preferences()

    async def async_init(self) -> None:
        """Initialize device details and logs."""
        await super().async_init()
        await self._async_init_logs()
        if self.standard_model:
            await self.refresh_notice_configs()

    async def update_device_detail(self) -> dict:
        """Read details from the Feeder Pro endpoint."""
        response = await self.account.request(
            "token/device/feederpro/detail", {"deviceId": self.id}
        )
        data = response.get("data") if response.get("returnCode", 0) == 0 else None
        if isinstance(data, dict):
            detail = data.get("deviceInfo", data)
        else:
            detail = None
        self.detail = detail if isinstance(detail, dict) else {}
        self._handle_listeners()
        return self.detail

    async def update_logs(self) -> list:
        """Read the five most recent feeding records."""
        response = await self.account.request(
            "token/device/feederpro/stats/log/top5", {"deviceId": self.id}
        )
        data = response.get("data") if response.get("returnCode", 0) == 0 else None
        logs = data.get("feederLogTop5") if isinstance(data, dict) else None
        self.logs = (
            [log for log in logs if isinstance(log, dict)]
            if isinstance(logs, list)
            else []
        )
        self._handle_listeners()
        return self.logs

    @property
    def state(self) -> str | None:
        """Return the food dispensing status."""
        return self.detail.get("foodOutStatus")

    @property
    def raw_weight(self) -> float | None:
        """Return the API bowl reading without assigning an unverified unit."""
        value = self.detail.get("weight")
        if value is None or isinstance(value, bool):
            return None
        try:
            weight = float(value)
        except (TypeError, ValueError):
            return None
        return weight if isfinite(weight) and weight >= 0 else None

    @property
    def weight_source_unit(self) -> str:
        """Use an explicitly verified per-account source unit, never guess."""
        unit = self.account.get_config(CONF_FEEDER_PRO_WEIGHT_SOURCE_UNIT, "unverified")
        return unit if unit in ("g", "oz") else "unverified"

    @property
    def weight(self) -> float | None:
        """Normalize verified bowl readings to grams for HA unit conversion."""
        raw = self.raw_weight
        if raw is None or self.weight_source_unit == "unverified":
            return None
        return raw * 28.349523125 if self.weight_source_unit == "oz" else raw

    def weight_attrs(self) -> dict:
        """Make the original reading available for unit verification."""
        return {"raw_api_weight": self.raw_weight, "source_unit": self.weight_source_unit}

    @property
    def power_source(self) -> str | None:
        """Only translate the power-source code observed in the audit."""
        return "Mains" if self.detail.get("feederproPowerModel") == "MAIN_POWER" else None

    @property
    def online(self) -> bool | None:
        """Return connectivity, accepting both list and detail formats."""
        for source in (self.detail, self.data):
            for key in ("online", "onlineStatus"):
                value = source.get(key)
                if isinstance(value, bool):
                    return value
                if value in ("ONLINE", "OFFLINE"):
                    return value == "ONLINE"
        return None

    @property
    def error(self) -> str | None:
        """Return the current device error message."""
        message = (
            self.detail.get("currentErrorMessage")
            or self.detail.get("error")
            or self.data.get("currentErrorMessage")
        )
        if message:
            return message
        errors = self.detail.get("deviceErrorList")
        code = self.detail.get("currentErrorType")
        if code == "NONE" and errors == []:
            return "No error reported"
        if isinstance(code, str) and code and code != "NONE":
            return code
        return None

    def _detail_bool(self, key: str) -> bool | None:
        """Accept only explicitly reported booleans."""
        value = self.detail.get(key)
        return value if isinstance(value, bool) else None

    def _detail_int(self, key: str) -> int | None:
        """Preserve zero; do not coerce missing values, strings or booleans."""
        value = self.detail.get(key)
        return value if type(value) is int and value >= 0 else None

    @property
    def child_lock(self) -> bool | None:
        """Reported key lock status."""
        return self._detail_bool("keyLockStatus")

    @property
    def night_mode(self) -> bool | None:
        """Reported night mode flag, not the current active interval."""
        return self._detail_bool("nightModeFlag")

    @property
    def schedules_enabled(self) -> bool | None:
        """Reported global timing switch; not proof scheduled mode is active."""
        return self._detail_bool("allTimingToggle")

    @property
    def desiccant_days_remaining(self) -> int | None:
        """Reported desiccant countdown in days."""
        return self._detail_int("desiccantCountdown")

    @property
    def smart_refill_setting(self) -> int | None:
        """Reported automatic refill setting, before write/unit validation."""
        return self._detail_int("autoFillNum")

    @property
    def maximum_daily_setting(self) -> int | None:
        """Reported maximum food-out setting, before write/unit validation."""
        return self._detail_int("maxFoodOutNumber")

    @property
    def serving_calibration(self) -> int | None:
        """Reported weight-of-unit setting, before source unit validation."""
        return self._detail_int("weightOfUnit")

    @property
    def scheduled_dispensing_limit(self) -> int | None:
        """Reported scheduled-mode food limit, before source unit validation."""
        return self._detail_int("foodLimitInTimingModel")

    @property
    def scheduled_servings_setting(self) -> int | None:
        """Reported scheduled food-out quantity."""
        return self._detail_int("timingFoodOutNum")

    def schedule_attrs(self) -> dict:
        """Expose the detail endpoint's timing summary without identifiers."""
        timings = self.detail.get("timings")
        if not isinstance(timings, list):
            return {"timings": None}
        return {
            "timings": [
                {key: item[key] for key in ("hour", "min", "num", "weekInfo")
                 if key in item}
                for item in timings if isinstance(item, dict)
            ],
            "enabled": self.schedules_enabled,
        }

    @staticmethod
    def _format_log_section(value, metric: bool) -> str:
        """Convert explicitly labelled masses, never infer an unlabeled unit."""
        text = str(value)
        if not metric:
            return text

        def to_grams(match):
            grams = float(match.group(1)) * 28.349523125
            return f"{grams:.1f}".rstrip("0").rstrip(".") + " g"

        return re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)\s*oz\b", to_grams, text, flags=re.IGNORECASE)

    @property
    def last_log(self) -> str | None:
        """Format the latest feeding record without missing-field placeholders."""
        log = self._last_log
        units = self.account.hass.config.units
        metric = getattr(units, "is_metric", True) is not False
        return " ".join(
            self._format_log_section(log[key], metric)
            if key in ("firstSection", "secondSection") else str(log[key])
            for key in ("time", "event", "firstSection", "secondSection")
            if log.get(key) is not None and log[key] != ""
        ) or None

    def state_attrs(self) -> dict:
        """Return additional read-only device status."""
        return {
            "auto_fill_status": self.detail.get("autoFillStatus"),
            "power_supply_status": self.detail.get("powerSupplyStatus"),
            "key_lock_status": self.detail.get("keyLockStatus"),
            "current_error_type": self.detail.get("currentErrorType"),
            "battery_status_code": self.detail.get("batteryStatus"),
            "feeding_mode_code": self.detail.get("currentModel"),
            "indicator_light_status": self.detail.get("indicatorLightStatus"),
            "power_model": self.detail.get("feederproPowerModel"),
            "bowl_balance_status_code": self.detail.get("balanceStatusOfBowl"),
            "reservoir_status_code": self.detail.get("totalStatus"),
            "timezone": self.detail.get("timezoneId"),
            "gmt_offset": self.detail.get("gmt"),
            "total_food_intake_raw": self.detail.get("totalFoodIntake"),
            "night_mode_start": self.detail.get("nightModeStartTime"),
            "night_mode_end": self.detail.get("nightModeEndTime"),
        }

    @property
    def hass_sensor(self) -> dict:
        """Return status, food tray weight, errors and recent feeding records."""
        return {
            "state": {
                "icon": "mdi:information",
                "state_attrs": self.state_attrs,
            },
            "weight": {
                "name": "Food tray weight",
                "icon": "mdi:weight-gram",
                "class": SensorDeviceClass.WEIGHT,
                "unit": UnitOfMass.GRAMS,
                "state_class": SensorStateClass.MEASUREMENT,
                "native_mass": True,
                "state_attrs": self.weight_attrs,
            },
            "error": {"icon": "mdi:alert-circle"},
            "reported_food_intake": {"name": "Reported food intake (raw)", "icon": "mdi:food",
                                     "state_attrs": self.reported_food_intake_attrs},
            "last_event_type": {"name": "Last feeding event type", "icon": "mdi:history"},
            "indicator_status_raw": {"name": "Indicator light reported status", "icon": "mdi:led-on"},
            "feeding_mode": {"name": "Feeding mode", "icon": "mdi:food"},
            "battery_status": {"name": "Backup battery status", "icon": "mdi:battery"},
            "reservoir_status": {"name": "Food container status", "icon": "mdi:food-variant"},
            "power_source": {"name": "Power source", "icon": "mdi:power-plug"},
            "desiccant_days_remaining": {
                "name": "Desiccant days remaining",
                "icon": "mdi:calendar-clock",
                "unit": UnitOfTime.DAYS,
            },
            "smart_refill_setting": {"name": "Smart refill setting"},
            "maximum_daily_setting": {"name": "Maximum daily feeding setting"},
            "serving_calibration": {"name": "Serving calibration"},
            "scheduled_dispensing_limit": {"name": "Scheduled dispensing limit"},
            "scheduled_servings_setting": {
                "name": "Scheduled feeding setting",
                "state_attrs": self.schedule_attrs,
            },
            "last_log": {
                "name": "Last feeding event",
                "icon": "mdi:message",
                "state_attrs": self.last_log_attrs,
            },
        }

    @property
    def hass_binary_sensor(self) -> dict:
        """Return the connectivity sensor."""
        return {
            "online": {
                "class": BinarySensorDeviceClass.CONNECTIVITY,
                "preserve_unknown": True,
            },
            "child_lock": {"name": "Child lock", "preserve_unknown": True},
            "night_mode": {"name": "Night mode enabled", "preserve_unknown": True},
            "schedules_enabled": {"name": "Schedules enabled", "preserve_unknown": True},
            **self.notice_sensors(),
        }

    @property
    def hass_select(self) -> dict:
        return {**self.control_selects(), **self.preference_selects()}

    @property
    def hass_light(self) -> dict:
        return self.preference_lights()

    @property
    def hass_switch(self) -> dict:
        return {**self.control_switches(), **self.notice_switches()}

    @property
    def hass_button(self) -> dict:
        return self.control_buttons()

    @property
    def hass_number(self) -> dict:
        return self.control_numbers()
