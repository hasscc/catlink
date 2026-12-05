"""Opt-in Fresh 2 Standard controls based on recovered app request contracts."""
import asyncio
from functools import partial
from math import isfinite
import re

from aiohttp import ClientError
from homeassistant.exceptions import HomeAssistantError

from ..const import CONF_FEEDER_PRO_EXPERIMENTAL_CONTROLS


class FeederProControls:
    """Experimental command adapters, isolated from other device families."""

    @property
    def standard_model(self) -> bool:
        return self.data.get("model") == "Standard_Edition"

    @property
    def controls_enabled(self) -> bool:
        return self.standard_model and (
            self.account.get_config(CONF_FEEDER_PRO_EXPERIMENTAL_CONTROLS, False) is True
        )

    @property
    def controls_available(self) -> bool:
        return self.controls_enabled and self.online is True and bool(self.detail)

    @property
    def feeding_mode(self) -> str | None:
        code = self.detail.get("currentModel")
        if not self.standard_model or type(code) is not int:
            return None
        return {0: "Smart", 1: "Scheduled"}.get(code)

    @property
    def battery_status(self) -> str | None:
        # App display mapping, not a battery percentage or electrical test.
        code = self.detail.get("batteryStatus")
        if not self.standard_model or type(code) is not int:
            return None
        return {1: "Low (reported)", 2: "Sufficient (reported)"}.get(code)

    @property
    def reservoir_status(self) -> str | None:
        value = self.detail.get("totalBalanceDesc")
        return value if isinstance(value, str) and value.strip() else None

    @property
    def smart_bowl_threshold(self) -> int | None:
        value = self.detail.get("foodBalanceLimit")
        if isinstance(value, str) and value.isascii() and value.isdecimal():
            return int(value)
        return value if type(value) is int else None

    @property
    def dispense_portions(self) -> int:
        return self._dispense_portions

    @dispense_portions.setter
    def dispense_portions(self, value):
        self._dispense_portions = self._checked_int(value, 1, 5)

    @staticmethod
    def _checked_int(value, minimum, maximum, step=1) -> int:
        if type(value) not in (int, float) or not isfinite(value):
            raise HomeAssistantError("Invalid feeder setting")
        if not minimum <= value <= maximum or value != int(value) or (int(value) - minimum) % step:
            raise HomeAssistantError("Feeder setting outside supported range")
        return int(value)

    async def _fresh_detail(self):
        if not self.controls_enabled or not self.account.token:
            raise HomeAssistantError("Fresh 2 experimental controls disabled or unauthenticated")
        detail = await self.update_device_detail()
        if not detail or self.online is not True:
            raise HomeAssistantError("Feeder offline or settings unavailable")
        return detail

    async def _write(self, suffix, fields):
        """One form POST; no redirects, retries or optimistic state."""
        try:
            response = await self.account.request(
                "token/device/feederpro/" + suffix,
                {"deviceId": self.id, **fields},
                "POST", _retry_auth=False, allow_redirects=False,
            )
        except (ClientError, TimeoutError, ValueError):
            raise HomeAssistantError("Feeder command outcome unknown; inspect the app before retrying") from None
        if not isinstance(response, dict) or type(response.get("returnCode")) is not int:
            raise HomeAssistantError("Feeder command outcome unknown; inspect the app before retrying")
        code = response["returnCode"]
        if code != 0 or response.get("success") is False:
            raise HomeAssistantError(f"Feeder rejected command (code {code})")
        return response

    async def _confirm(self, predicate):
        for attempt in range(3):
            if attempt:
                await asyncio.sleep(1)
            await self.update_device_detail()
            if predicate():
                return True
        raise HomeAssistantError("Cloud accepted command but read-back is unconfirmed; inspect the app")

    async def set_boolean(self, field, suffix, parameter, enabled, **kwargs):
        async with self._control_lock:
            await self._fresh_detail()
            current = getattr(self, field)
            if current is None:
                raise HomeAssistantError("Current feeder setting unknown")
            if current is enabled:
                return True
            await self._write(suffix, {parameter: str(enabled).lower()})
            return await self._confirm(lambda: getattr(self, field) is enabled)

    async def set_scheduled_limit(self, value):
        value = self._checked_int(value, 50, 150, 10)
        async with self._control_lock:
            await self._fresh_detail()
            if self.feeding_mode != "Scheduled":
                raise HomeAssistantError("Scheduled limit requires Scheduled mode")
            await self._write("foodLimitInTimingModel", {"foodLimitInTimingModel": str(value)})
            return await self._confirm(lambda: self.scheduled_dispensing_limit == value)

    async def set_mode(self, mode, **kwargs):
        async with self._control_lock:
            await self._fresh_detail()
            if mode not in ("Smart", "Scheduled") or self.feeding_mode is None:
                raise HomeAssistantError("Unknown feeding mode")
            if self.feeding_mode == mode:
                return True
            return await self._apply_mode(mode)

    async def _apply_mode(self, mode, updates=None):
        updates = updates or {}
        if mode == "Smart":
            count = self._checked_int(updates.get("foodOutCount", self.smart_refill_setting), 1, 5)
            maximum = self._checked_int(updates.get("maxFood", self.maximum_daily_setting), 1, 200)
            balance = self._checked_int(updates.get("foodBalance", self.smart_bowl_threshold), 5, 30)
            fields = {"feederproRunMode": "00", "maxFood": str(maximum),
                      "foodOutCount": str(count), "foodBalance": str(balance)}
            predicate = lambda: (self.feeding_mode == "Smart" and
                                  self.smart_refill_setting == count and
                                  self.maximum_daily_setting == maximum and
                                  self.smart_bowl_threshold == balance)
        else:
            count = self._checked_int(self.smart_refill_setting, 1, 5)
            fields = {"feederproRunMode": "01", "foodOutCount": str(count)}
            predicate = lambda: self.feeding_mode == "Scheduled"
        await self._write("switchMode/v2", fields)
        return await self._confirm(predicate)

    async def set_smart_parameter(self, parameter, value):
        bounds = {"foodOutCount": (1, 5), "maxFood": (1, 200), "foodBalance": (5, 30)}
        if parameter not in bounds:
            raise HomeAssistantError("Unsupported smart feeding parameter")
        value = self._checked_int(value, *bounds[parameter])
        async with self._control_lock:
            await self._fresh_detail()
            if self.feeding_mode != "Smart":
                raise HomeAssistantError("Smart settings require Smart mode")
            return await self._apply_mode("Smart", {parameter: value})

    async def dispense(self):
        async with self._control_lock:
            await self._fresh_detail()
            portions = self._checked_int(self.dispense_portions, 1, 5)
            await self._write("v2/foodOut", {"foodOutNum": str(portions)})
            # Cloud acknowledgement does not prove physical dispensing.
            return True

    async def reset_desiccant(self):
        async with self._control_lock:
            await self._fresh_detail()
            await self._write("desiccant/reset", {})
            return await self._confirm(lambda: self.desiccant_days_remaining == 30)

    @staticmethod
    def _checked_time(value):
        if not isinstance(value, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
            raise HomeAssistantError("Use a device-local HH:MM time")
        return value

    async def _read_timings(self):
        try:
            response = await self.account.request(
                "token/device/feederpro/timings", {"deviceId": self.id},
                "POST", _retry_auth=False, allow_redirects=False,
            )
        except (ClientError, TimeoutError, ValueError):
            raise HomeAssistantError("Could not read feeder schedules") from None
        data = response.get("data") if isinstance(response, dict) and response.get("returnCode") == 0 else None
        rows = data.get("timings") if isinstance(data, dict) else None
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise HomeAssistantError("Could not read feeder schedules")
        return rows

    @staticmethod
    def _slot_time(row):
        return f"{row.get('hour')}:{row.get('min')}"

    @staticmethod
    def _find_slot(rows, time):
        matches = [row for row in rows if FeederProControls._slot_time(row) == time]
        if len(matches) != 1:
            raise HomeAssistantError("Schedule time is missing or ambiguous")
        return matches[0]

    async def change_schedule(self, operation, time, new_time=None, servings=None, enabled=None):
        """Edit schedules using device-local time, preserving weekday encoding.

        New schedules are daily only until individual weekday coding is verified.
        Existing recurrence is preserved exactly when editing a slot.
        """
        time = self._checked_time(time)
        if operation not in ("add", "edit", "delete", "toggle"):
            raise HomeAssistantError("Unsupported schedule operation")
        async with self._control_lock:
            await self._fresh_detail()
            rows = await self._read_timings()
            if operation == "add":
                target = time
                count = self._checked_int(servings, 1, 5)
                repeat = "1,2,3,4,5,6,7"
                if any(self._slot_time(row) == target for row in rows):
                    raise HomeAssistantError("Schedule time already exists")
                suffix, fields = "addTiming/v2", {"timingSetting": f"{target}-{count}-{repeat}"}
            else:
                slot = self._find_slot(rows, time)
                timing_id = slot.get("id")
                if not isinstance(timing_id, str) or not timing_id:
                    raise HomeAssistantError("Schedule identifier unavailable")
                fields = {"timingId": timing_id}
                if operation == "edit":
                    target = self._checked_time(new_time) if new_time is not None else time
                    count = self._checked_int(servings if servings is not None else slot.get("num"), 1, 5)
                    repeat = slot.get("repeat")
                    if not isinstance(repeat, str) or not re.fullmatch(r"[1-7](?:,[1-7]){0,6}", repeat):
                        raise HomeAssistantError("Existing recurrence format unknown")
                    if target != time and any(self._slot_time(row) == target for row in rows):
                        raise HomeAssistantError("Schedule time already exists")
                    suffix = "updTiming/v2"
                    fields["timingSetting"] = f"{target}-{count}-{repeat}"
                elif operation == "delete":
                    suffix = "delTiming"
                else:
                    if type(enabled) is not bool:
                        raise HomeAssistantError("Enable value required")
                    if slot.get("enable") is enabled:
                        return True
                    suffix = "timingToggle"
                    fields["enable"] = str(enabled).lower()
            await self._write(suffix, fields)
            for attempt in range(3):
                if attempt:
                    await asyncio.sleep(1)
                after = await self._read_timings()
                if operation in ("add", "edit"):
                    matches = [row for row in after if self._slot_time(row) == target and
                               row.get("num") == count and row.get("repeat") == repeat]
                    ok = len(matches) == 1
                    if operation == "edit":
                        ok = ok and matches[0].get("enable") is slot.get("enable")
                elif operation == "delete":
                    ok = not any(row.get("id") == timing_id for row in after)
                else:
                    ok = any(row.get("id") == timing_id and row.get("enable") is enabled for row in after)
                if ok:
                    await self.update_device_detail()
                    return True
            raise HomeAssistantError("Schedule read-back unconfirmed; inspect app before retrying")

    async def set_night_interval(self, enabled, start, end):
        """Send an explicitly selected interval; do not invent missing times."""
        if type(enabled) is not bool:
            raise HomeAssistantError("Enable value required")
        start, end = self._checked_time(start), self._checked_time(end)
        if start == end:
            raise HomeAssistantError("Night interval must have distinct start and end")
        async with self._control_lock:
            await self._fresh_detail()
            await self._write("nightmode", {
                "switchFlag": str(enabled).lower(), "startTime": start, "endTime": end,
            })
            return await self._confirm(lambda: self.night_mode is enabled and (
                not enabled or (self.detail.get("nightModeStartTime") == start and
                                self.detail.get("nightModeEndTime") == end)
            ))

    async def maintenance(self, operation, confirmed):
        """Deliberate maintenance only; calibration may physically dispense."""
        if confirmed is not True:
            raise HomeAssistantError("Explicit maintenance confirmation required")
        suffix = {"scale_zero": "return2Zero", "serving_calibration": "recalibration"}.get(operation)
        if suffix is None:
            raise HomeAssistantError("Unknown maintenance operation")
        async with self._control_lock:
            await self._fresh_detail()
            await self._write(suffix, {})
            # Start acknowledgement only; no guessed result state machine.
            return True

    def control_selects(self):
        if not self.controls_enabled:
            return {}
        return {"feeding_mode": {"name": "Feeding mode control",
                "options": ["Smart", "Scheduled"], "async_select": self.set_mode,
                "available": lambda: self.controls_available and self.feeding_mode is not None}}

    def control_switches(self):
        if not self.controls_enabled:
            return {}
        options = {}
        for field, label, suffix, parameter in (
            ("child_lock", "Child lock control", "keyLock/setting", "lockStatus"),
            ("schedules_enabled", "Schedules control", "allTimingToggle", "enable"),
        ):
            options[field] = {
                "name": label,
                "async_turn_on": partial(self.set_boolean, field, suffix, parameter, True),
                "async_turn_off": partial(self.set_boolean, field, suffix, parameter, False),
                "available": lambda field=field: self.controls_available and getattr(self, field) is not None,
            }
        return options

    def control_buttons(self):
        if not self.controls_enabled:
            return {}
        return {
            "feed": {"name": "Dispense food", "icon": "mdi:food", "async_press": self.dispense,
                     "available": lambda: self.controls_available},
            "reset_desiccant": {"name": "Reset desiccant countdown", "icon": "mdi:calendar-refresh",
                                "async_press": self.reset_desiccant,
                                "available": lambda: self.controls_available},
        }

    def control_numbers(self):
        if not self.controls_enabled:
            return {}
        options = {"dispense_portions": {"name": "Manual dispensing servings", "min": 1, "max": 5,
                                          "async_set_value": self.set_dispense_portions,
                                          "available": lambda: self.controls_available}}
        for field, label, parameter, minimum, maximum in (
            ("smart_refill_setting", "Smart refill servings", "foodOutCount", 1, 5),
            ("maximum_daily_setting", "Smart daily maximum servings", "maxFood", 1, 200),
            ("smart_bowl_threshold", "Smart bowl threshold", "foodBalance", 5, 30),
        ):
            options[field] = {
                "name": label, "min": minimum, "max": maximum,
                "async_set_value": partial(self.set_smart_parameter, parameter),
                "available": lambda field=field: (
                    self.controls_available and self.feeding_mode == "Smart" and getattr(self, field) is not None
                ),
            }
        options["scheduled_dispensing_limit"] = {
            "name": "Scheduled dispensing limit control", "min": 50, "max": 150, "step": 10,
            "async_set_value": self.set_scheduled_limit,
            "available": lambda: self.controls_available and self.feeding_mode == "Scheduled"
                        and self.scheduled_dispensing_limit is not None,
        }
        return options

    async def set_dispense_portions(self, value):
        self.dispense_portions = value
