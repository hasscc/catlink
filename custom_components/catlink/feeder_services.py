"""Explicit device-targeted actions for Fresh 2 experimental maintenance."""
import voluptuous as vol

from homeassistant.const import CONF_DEVICES
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, device_registry as dr

from .const import DOMAIN
from .devices.feeder_pro import FeederProDevice


def async_register_feeder_services(hass):
    """Register actions once; no arbitrary endpoints or raw cloud IDs."""
    def resolve(call):
        entry = dr.async_get(hass).async_get(call.data["device_id"])
        if entry is None:
            raise HomeAssistantError("Unknown HA device")
        devices = hass.data[DOMAIN][CONF_DEVICES].values()
        matches = [device for device in devices if isinstance(device, FeederProDevice)
                   and (DOMAIN, f"{device.type}_{device.mac}") in entry.identifiers]
        if len(matches) != 1 or not matches[0].controls_enabled:
            raise HomeAssistantError("Fresh 2 experimental controls unavailable")
        return matches[0]

    async def schedule(call):
        device = resolve(call)
        await device.change_schedule(
            call.data["operation"], call.data["time"], call.data.get("new_time"),
            call.data.get("servings"), call.data.get("enabled"),
        )

    async def night(call):
        await resolve(call).set_night_interval(
            call.data["enabled"], call.data["start"], call.data["end"],
        )

    async def maintenance(call):
        await resolve(call).maintenance(call.data["operation"], call.data["confirmed"])

    schemas = {
        "fresh2_schedule": (schedule, vol.Schema({
            vol.Required("device_id"): cv.string,
            vol.Required("operation"): vol.In(["add", "edit", "delete", "toggle"]),
            vol.Required("time"): cv.string,
            vol.Optional("new_time"): cv.string,
            vol.Optional("servings"): vol.All(int, vol.Range(min=1, max=5)),
            vol.Optional("enabled"): bool,
        })),
        "fresh2_night_mode": (night, vol.Schema({
            vol.Required("device_id"): cv.string,
            vol.Required("enabled"): bool,
            vol.Required("start"): cv.string,
            vol.Required("end"): cv.string,
        })),
        "fresh2_maintenance": (maintenance, vol.Schema({
            vol.Required("device_id"): cv.string,
            vol.Required("operation"): vol.In(["scale_zero", "serving_calibration"]),
            vol.Required("confirmed"): bool,
        })),
    }
    for name, (handler, schema) in schemas.items():
        if not hass.services.has_service(DOMAIN, name):
            hass.services.async_register(DOMAIN, name, handler, schema=schema)
