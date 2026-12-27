"""One confirmation step. The monitor IP (only needed for `vimar_k40955.say`) can be set here or in the options."""
from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig, SelectSelectorMode

DOMAIN = "vimar_k40955"
CONF_HOST = "host"
CONF_VIDEO_MODE = "video_mode"
VIDEO_MODES = ["webrtc", "mse"]


class VimarDoorCardConfigFlow(ConfigFlow, domain=DOMAIN):
    """Adds the door card to the dashboards."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        return VimarOptionsFlow()

    async def async_step_user(self, user_input: dict | None = None) -> ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if user_input is not None:
            return self.async_create_entry(title="Vimar K40955 door card", data={},
                                           options={CONF_HOST: user_input.get(CONF_HOST, "").strip()})
        return self.async_show_form(step_id="user", data_schema=vol.Schema({vol.Optional(CONF_HOST, default=""): str}))


class VimarOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict | None = None) -> ConfigFlowResult:
        opts = self.config_entry.options
        if user_input is not None:
            return self.async_create_entry(data={
                CONF_HOST: user_input.get(CONF_HOST, "").strip(),
                CONF_VIDEO_MODE: user_input.get(CONF_VIDEO_MODE, "webrtc"),
            })
        return self.async_show_form(step_id="init", data_schema=vol.Schema({
            vol.Optional(CONF_HOST, default=opts.get(CONF_HOST, "")): str,
            vol.Required(CONF_VIDEO_MODE, default=opts.get(CONF_VIDEO_MODE, "webrtc")): SelectSelector(
                SelectSelectorConfig(options=VIDEO_MODES, translation_key="video_mode", mode=SelectSelectorMode.DROPDOWN)),
        }))
