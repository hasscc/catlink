"""Fresh 2 preferences with explicit request contracts and read-back.

The indicator request codes are distinct from the response enum. Unknown
response codes stay unknown until a supervised on transition is observed.
Notification permissions are taken from the live list, not hardcoded.
"""
import asyncio
from functools import partial
import re
from time import monotonic

from aiohttp import ClientError
from homeassistant.exceptions import HomeAssistantError


class FeederProPreferences:
    """Optional indicator and notification preferences."""

    def _init_preferences(self):
        self._notice_lock = asyncio.Lock()
        self._notice_items = {}
        self._notice_config = {}
        self._notice_refresh_at = 0.0
        self._indicator_on_code = None

    @property
    def indicator_status_raw(self):
        value = self.detail.get("indicatorLightStatus")
        return value if isinstance(value, str) and value else None

    @property
    def indicator_light(self):
        raw = self.indicator_status_raw
        if raw == "CLOSE":
            return "Off"
        if raw is not None and raw == self._indicator_on_code:
            return "On"
        return None

    async def set_indicator(self, option, **kwargs):
        """Use app request codes and require a subsequent device detail read."""
        if option not in ("On", "Off"):
            raise HomeAssistantError("Unknown indicator option")
        async with self._control_lock:
            await self._fresh_detail()
            before = self.indicator_status_raw
            if self.indicator_light == option:
                return True
            await self._write("light/indicator/setting", {"status": "00" if option == "On" else "02"})

            def confirmed():
                raw = self.indicator_status_raw
                if option == "Off":
                    return raw == "CLOSE"
                # The app maps non-CLOSE/non-AUTO_INDUCTION values to its on
                # UI branch, but the actual on enum is not yet documented.
                # Require a change and retain only this observed code.
                if raw and raw not in ("CLOSE", "AUTO_INDUCTION") and raw != before:
                    self._indicator_on_code = raw
                    self._handle_listeners()
                    return True
                return raw is not None and raw == self._indicator_on_code

            return await self._confirm(confirmed)

    def preference_selects(self):
        if not self.controls_enabled:
            return {}
        return {"indicator_light": {
            "name": "Indicator light (experimental)", "icon": "mdi:led-on",
            "options": ["On", "Off"], "async_select": self.set_indicator,
            "available": lambda: self.controls_available,
        }}

    def preference_lights(self):
        """Expose the existing indicator command as an on/off light."""
        if not self.controls_enabled:
            return {}
        return {"indicator_light": {
            "name": "Indicator light",
            "icon": "mdi:led-on",
            "state_value": lambda: self.indicator_light,
            "state_attrs": lambda: {"reported_status": self.indicator_status_raw},
            "async_turn_on": partial(self.set_indicator, "On"),
            "async_turn_off": partial(self.set_indicator, "Off"),
            "available": lambda: self.controls_available,
        }}

    @property
    def reported_food_intake(self):
        """Return the reported value, not an asserted mass or daily total."""
        value = self.detail.get("totalFoodIntake")
        if isinstance(value, str) and value.strip():
            return value
        if type(value) in (int, float):
            return value
        return None

    def reported_food_intake_attrs(self):
        return {"source_field": "totalFoodIntake", "unit_verified": False,
                "period_verified": False}

    @property
    def last_event_type(self):
        value = self._last_log.get("type")
        return value if isinstance(value, str) and value else None

    async def _read_notice_configs(self):
        """Fetch current preferences; malformed/failing reads invalidate state."""
        try:
            response = await self.account.request(
                "token/device/feederpro/noticeConfig/list", {"deviceId": self.id},
                "GET", _retry_auth=False, allow_redirects=False,
            )
        except (ClientError, TimeoutError, ValueError):
            return None
        data = response.get("data") if isinstance(response, dict) and response.get("returnCode") == 0 and response.get("success") is not False else None
        rows = data.get("noticeConfigs") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return None
        parsed = {}
        duplicates = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            code = row.get("noticeItem")
            if not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9_]{1,100}", code):
                continue
            if code in parsed:
                duplicates.add(code)
            label = row.get("noticeItemName")
            parsed[code] = {
                "label": label if isinstance(label, str) and label.strip() else code,
                "state": row.get("noticeSwitch") if type(row.get("noticeSwitch")) is bool else None,
                "disabled": row.get("disabled") if type(row.get("disabled")) is bool else None,
            }
        for code in duplicates:
            parsed[code]["state"] = None
            parsed[code]["disabled"] = None
        return parsed

    async def _refresh_notices_locked(self):
        rows = await self._read_notice_configs()
        self._notice_config = rows if rows is not None else {}
        for code, row in self._notice_config.items():
            self._notice_items.setdefault(code, row["label"])
        self._notice_refresh_at = monotonic()
        self._handle_listeners()
        return rows is not None

    async def refresh_notice_configs(self):
        """Poll at most once per five minutes; read fresh before every write."""
        async with self._notice_lock:
            if not self._notice_refresh_at or monotonic() - self._notice_refresh_at >= 300:
                await self._refresh_notices_locked()

    def notice_state(self, code):
        return self._notice_config.get(code, {}).get("state")

    def notice_writable(self, code):
        row = self._notice_config.get(code, {})
        return row.get("disabled") is False and type(row.get("state")) is bool

    def notice_attrs(self, code):
        return {"notice_item": code, "disabled": self._notice_config.get(code, {}).get("disabled")}

    async def set_notice(self, code, enabled, **kwargs):
        if type(enabled) is not bool:
            raise HomeAssistantError("Notification state must be boolean")
        async with self._control_lock:
            await self._fresh_detail()
            async with self._notice_lock:
                if not await self._refresh_notices_locked() or not self.notice_writable(code):
                    raise HomeAssistantError("Notification preference is disabled or unavailable")
                if self.notice_state(code) is enabled:
                    return True
                await self._write("noticeConfig/set", {
                    "noticeItem": code, "noticeSwitch": str(enabled).lower(),
                })
                for attempt in range(3):
                    if attempt:
                        await asyncio.sleep(1)
                    if await self._refresh_notices_locked() and self.notice_state(code) is enabled:
                        return True
                raise HomeAssistantError("Notification read-back unconfirmed; inspect app before retrying")

    def notice_sensors(self):
        """Expose current and locked preferences without inventing state."""
        return {"notice_" + code: {
            "name": "Notification: " + label,
            "state_value": partial(self.notice_state, code),
            "state_attrs": partial(self.notice_attrs, code),
            "preserve_unknown": True,
        } for code, label in self._notice_items.items()}

    def notice_switches(self):
        if not self.controls_enabled:
            return {}
        return {"notice_" + code: {
            "name": "Notification control: " + label,
            "state_value": partial(self.notice_state, code),
            "state_attrs": partial(self.notice_attrs, code),
            "preserve_unknown": True,
            "available": lambda code=code: self.controls_available and self.notice_writable(code),
            "async_turn_on": partial(self.set_notice, code, True),
            "async_turn_off": partial(self.set_notice, code, False),
        } for code, label in self._notice_items.items() if self.notice_writable(code)}
