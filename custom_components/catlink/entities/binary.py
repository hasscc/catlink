"""Binary entities for CatLink integration."""

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.const import STATE_OFF, STATE_ON

from ..devices.base import Device
from .base import CatlinkEntity


class CatlinkBinaryEntity(CatlinkEntity):
    """CatlinkBinaryEntity."""

    def __init__(self, name, device: Device, option=None) -> None:
        """Initialize the entity."""
        super().__init__(name, device, option)
        self._attr_is_on = False

    def update(self) -> None:
        """Update the entity."""
        super().update()
        if callable(self._option.get("state_value")) or hasattr(self._device, self._name):
            value = self._attr_state
            self._attr_is_on = (
                None if value is None and self._option.get("preserve_unknown")
                else bool(value)
            )
        else:
            self._attr_is_on = False

    @property
    def state(self) -> str | None:
        """Return the state without treating missing telemetry as off."""
        if self._attr_is_on is None:
            return None
        return STATE_ON if self._attr_is_on else STATE_OFF


class CatlinkBinarySensorEntity(CatlinkBinaryEntity, BinarySensorEntity):
    """Binary sensor entity for CatLink."""

    _entity_id_format = "binary_sensor.{}"
