"""Sensor entity for CatLink integration."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import UnitOfMass

from .base import CatlinkEntity


class CatlinkSensorEntity(CatlinkEntity, SensorEntity):
    """Sensor entity for CatLink."""

    _entity_id_format = "sensor.{}"


class CatlinkMassSensorEntity(CatlinkSensorEntity):
    """Native HA mass sensor for explicitly normalized feeder measurements."""

    # CatlinkEntity's legacy state property bypasses HA's unit conversion.
    # Use the platform implementation for this opt-in sensor only.
    state = SensorEntity.state

    def __init__(self, name, device, option=None) -> None:
        super().__init__(name, device, option)
        units = self.account.hass.config.units
        self._attr_suggested_unit_of_measurement = (
            UnitOfMass.OUNCES if getattr(units, "is_metric", True) is False
            else UnitOfMass.GRAMS
        )

    @property
    def native_value(self) -> float | None:
        """Return grams; HA handles the selected display unit."""
        return self._device.weight
