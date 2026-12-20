"""Entity registry for CatLink integration."""

from .binary import CatlinkBinarySensorEntity
from .button import CatlinkButtonEntity
from .light import CatlinkLightEntity
from .number import CatlinkNumberEntity
from .select import CatlinkSelectEntity
from .sensor import CatlinkSensorEntity
from .switch import CatlinkSwitchEntity

DOMAIN_ENTITY_CLASSES: dict[str, type] = {
    "sensor": CatlinkSensorEntity,
    "binary_sensor": CatlinkBinarySensorEntity,
    "switch": CatlinkSwitchEntity,
    "select": CatlinkSelectEntity,
    "button": CatlinkButtonEntity,
    "number": CatlinkNumberEntity,
    "light": CatlinkLightEntity,
}
