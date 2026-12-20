"""On/off light entities for CatLink indicators."""

from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.const import STATE_OFF, STATE_ON

from .base import CatlinkEntity


class CatlinkLightEntity(CatlinkEntity, LightEntity):
    """Expose the indicator with no unsupported brightness or color modes."""

    _entity_id_format = "light.{}"
    _attr_supported_color_modes = {ColorMode.ONOFF}
    _attr_color_mode = ColorMode.ONOFF

    @property
    def is_on(self) -> bool | None:
        value = self._option["state_value"]()
        if value == "On":
            return True
        if value == "Off":
            return False
        return None

    @property
    def state(self) -> str | None:
        """Keep unknown read-back unknown, rather than reporting false."""
        value = self.is_on
        return None if value is None else STATE_ON if value else STATE_OFF

    async def async_turn_on(self, **kwargs):
        """Send a single command and defer state to confirmed device read-back."""
        await self._option["async_turn_on"]()

    async def async_turn_off(self, **kwargs):
        """Send a single command and defer state to confirmed device read-back."""
        await self._option["async_turn_off"]()
