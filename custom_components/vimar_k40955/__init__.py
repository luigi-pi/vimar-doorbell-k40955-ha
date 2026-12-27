"""Vimar K40955 door card + the service `vimar_k40955.say` (play text or audio on the outdoor unit).

The card: serves the dashboard card of this repository and loads it on every dashboard. The monitor programs, the
MQTT package, the go2rtc stream and the relay script stay as described in docs/. The card file next to this one is a
copy of home-assistant/vimar-door-card.js (CI checks that both are identical).

The service: docs/05-say-at-the-door.md. All of its logic is in talk.py; this file only connects it to Home Assistant.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import voluptuous as vol
from homeassistant.components import mqtt
from homeassistant.components.frontend import add_extra_js_url, remove_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.loader import async_get_integration

from . import talk

_LOGGER = logging.getLogger(__name__)

DOMAIN = "vimar_k40955"
CARD_URL = f"/{DOMAIN}/vimar-door-card.js"
_CARD_FILE = Path(__file__).parent / "vimar-door-card.js"

CONF_HOST = "host"
CONF_VIDEO_MODE = "video_mode"                              # options: "webrtc" (default) or "mse"
VIDEO_MODE_ENTITY = "sensor.vimar_k40955_video_mode"       # state read by the card (no platform, no polling)
MQTT_BASE = "vimar/k40955"                                  # same base as the monitor's bridge and the package
CALL_STATE = "sensor.vimar_k40955_call_state"
CALL_OWNER = "input_text.vimar_call_owner"                  # optional entity of the package

SAY_SCHEMA = vol.All(
    vol.Schema({
        vol.Exclusive("message", "source"): cv.string,
        vol.Exclusive("media", "source"): cv.string,         # absolute path (allowlist_external_dirs) or http(s) URL (allowlist_external_urls)
        vol.Optional("tts_entity_id"): cv.entity_id,
        vol.Optional("language"): cv.string,
        vol.Optional("volume", default=1.0): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=10)),
        vol.Optional("lead_in", default=2.0): vol.All(vol.Coerce(float), vol.Range(min=0, max=6)),
        vol.Optional(CONF_HOST): cv.string,
    }),
    cv.has_at_least_one_key("message", "media"),
)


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

    mode = entry.options.get(CONF_VIDEO_MODE)
    hass.states.async_set(VIDEO_MODE_ENTITY, mode if mode in ("webrtc", "mse") else "webrtc",
                          {"friendly_name": "Vimar video transport", "icon": "mdi:video-wireless"})
    _LOGGER.info("video transport option: %s (the card applies it from the next video start)",
                 hass.states.get(VIDEO_MODE_ENTITY).state)

    data["host"] = entry.options.get(CONF_HOST) or entry.data.get(CONF_HOST) or ""
    data["lock"] = asyncio.Lock()
    entry.async_on_unload(entry.add_update_listener(_reload))

    async def say(call: ServiceCall) -> None:
        await _say(hass, call)

    hass.services.async_register(DOMAIN, "say", say, schema=SAY_SCHEMA)
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _state(hass: HomeAssistant) -> str:
    st = hass.states.get(CALL_STATE)
    return st.state if st else "unknown"


async def _wait_state(hass: HomeAssistant, wanted: str, timeout: float) -> bool:
    end = hass.loop.time() + timeout
    while hass.loop.time() < end:
        if _state(hass) == wanted:
            return True
        await asyncio.sleep(0.1)
    return _state(hass) == wanted


async def _audio_bytes(hass: HomeAssistant, d: dict) -> bytes:
    """Everything heavy happens here, before the door is touched: text-to-speech or any file/URL -> A-law 8 kHz."""
    try:
        if d.get("message"):
            from homeassistant.components import tts
            media_id = tts.generate_media_source_id(
                hass, d["message"], engine=d.get("tts_entity_id"), language=d.get("language"))
            _, raw = await tts.async_get_media_source_audio(hass, media_id)
            return await talk.to_pcma(raw, d["volume"])
        media = talk.validate_media(d["media"], hass.config.is_allowed_path, hass.config.is_allowed_external_url)
        return await talk.to_pcma(media, d["volume"])
    except talk.TalkError as err:
        raise HomeAssistantError(str(err)) from err


async def _say(hass: HomeAssistant, call: ServiceCall) -> None:
    d = hass.data[DOMAIN]
    try:
        host = talk.validate_host(call.data.get(CONF_HOST), d["host"])
    except talk.TalkError as err:
        raise HomeAssistantError(f"vimar_k40955.say: {err}") from err
    if d["lock"].locked():
        raise HomeAssistantError("vimar_k40955.say: another announcement is playing")
    async with d["lock"]:
        pcma = await _audio_bytes(hass, call.data)
        if _state(hass) != "idle":
            raise HomeAssistantError(
                f"vimar_k40955.say: not played, the door is busy (call state is '{_state(hass)}')")
        if hass.states.get(CALL_OWNER):                     # not a person: keeps the "phone screen off" hang-up away
            await hass.services.async_call("input_text", "set_value",
                                           {"entity_id": CALL_OWNER, "value": "announcement"}, blocking=True)
        await mqtt.async_publish(hass, f"{MQTT_BASE}/cmd/answer_remote", "PRESS")
        try:
            if not await _wait_state(hass, "answered_HA", 8):
                raise HomeAssistantError(
                    f"vimar_k40955.say: the monitor did not open the call audio (call state '{_state(hass)}'); "
                    "check the bridge log")
            try:
                secs = await talk.play(host, pcma, lead_in=call.data["lead_in"])
            except talk.TalkError as err:
                raise HomeAssistantError(f"vimar_k40955.say: {err}") from err
            _LOGGER.info("played %.1f s at the door", secs)
        finally:
            if _state(hass) == "answered_HA":               # only our own call: never end a phone's or the monitor's
                await mqtt.async_publish(hass, f"{MQTT_BASE}/cmd/end_remote", "PRESS")
            if (st := hass.states.get(CALL_OWNER)) and st.state == "announcement":
                await hass.services.async_call("input_text", "set_value",
                                               {"entity_id": CALL_OWNER, "value": ""}, blocking=True)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Take the card out of the frontend again (the served path stays until the next restart)."""
    hass.services.async_remove(DOMAIN, "say")
    hass.states.async_remove(VIDEO_MODE_ENTITY)
    url = hass.data.get(DOMAIN, {}).pop("url", None)
    if url:
        remove_extra_js_url(hass, url)
    return True
