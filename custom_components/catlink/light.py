"""Support for CatLink indicator lights."""

from homeassistant.components.light import DOMAIN as ENTITY_DOMAIN

from .helpers import Helper, async_setup_domain_platform

async_setup_entry = Helper.async_setup_entry_for(ENTITY_DOMAIN)


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Set up the CatLink light platform."""
    await async_setup_domain_platform(hass, ENTITY_DOMAIN, async_add_entities)
