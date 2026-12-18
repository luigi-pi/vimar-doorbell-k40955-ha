"""Vimar K40955 door card: serves the dashboard card of this repository and loads it on every dashboard.

Nothing else is installed here. The monitor programs, the MQTT package, the go2rtc stream and the relay script
stay as described in docs/. The card file next to this one is a copy of home-assistant/vimar-door-card.js (CI
checks that both are identical).
"""
from __future__ import annotations

from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url, remove_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

DOMAIN = "vimar_k40955"
CARD_URL = f"/{DOMAIN}/vimar-door-card.js"
_CARD_FILE = Path(__file__).parent / "vimar-door-card.js"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Serve the card file (once per run) and add it to the frontend as a JavaScript module."""
    data = hass.data.setdefault(DOMAIN, {})
    if not data.get("path_registered"):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(CARD_URL, str(_CARD_FILE), cache_headers=False)]
        )
        data["path_registered"] = True
    integration = await async_get_integration(hass, DOMAIN)
    data["url"] = f"{CARD_URL}?v={integration.version}"   # new version -> the browser loads the new file
    add_extra_js_url(hass, data["url"])
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Take the card out of the frontend again (the served path stays until the next restart)."""
    url = hass.data.get(DOMAIN, {}).pop("url", None)
    if url:
        remove_extra_js_url(hass, url)
    return True
