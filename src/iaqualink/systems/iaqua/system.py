from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, ClassVar, cast

import httpx

from iaqualink.const import AQUALINK_API_KEY
from iaqualink.exception import (
    AqualinkInvalidParameterException,
    AqualinkServiceException,
    AqualinkServiceUnauthorizedException,
)
from iaqualink.system import AqualinkSystem, SystemStatus
from iaqualink.systems.iaqua.device import (
    _HOME_DEVICE_MAP,
    _SWC_BOOST_BUTTON_MAP,
    _SWC_CONFIG_DEVICE_MAP,
    ICL_CUSTOM_COLOR_ID,
    ICL_CUSTOM_COLOR_NAME,
    IaquaAuxSwitch,
    IaquaBinarySensor,
    IaquaBinaryState,
    IaquaClimate,
    IaquaDevice,
    IaquaDimmableLight,
    IaquaHeatPump,
    IaquaHeatPumpAlertSensor,
    IaquaHeatPumpMode,
    IaquaHeatPumpStatusSensor,
    IaquaIclLight,
    IaquaLightSwitch,
    IaquaOneTouchSwitch,
    IaquaSetPoint,
    IaquaVSPump,
    IaquaZoneStatus,
    light_subtype_to_class,
)
from iaqualink.systems.iaqua.enums import (
    IaquaBoostControl,
    IaquaBoostMode,
    IaquaBoostStatus,
    IaquaSystemStatus,
    IaquaSystemType,
    IaquaTemperatureUnit,
)
from iaqualink.utils.redact import mask_serial, redact_value

if TYPE_CHECKING:
    from iaqualink.client import AqualinkClient
    from iaqualink.typing import Payload

# v2 session endpoint (p-api); used for all get_*/set_* commands.
# r-api hosts v1 / swc endpoints — kept here for future reference.
IAQUA_SESSION_URL = "https://p-api.iaqualink.net/v2/mobile/session.json"
IAQUA_SESSION_V1_URL = "https://r-api.iaqualink.net/v1/mobile/session.json"

IAQUA_COMMAND_GET_DEVICES = "get_devices"
IAQUA_COMMAND_GET_HOME = "get_home"
IAQUA_COMMAND_GET_ONETOUCH = "get_onetouch"

IAQUA_COMMAND_SET_AUX = "set_aux"
IAQUA_COMMAND_SET_ONETOUCH = "set_onetouch"
IAQUA_COMMAND_SET_LIGHT = "set_light"
IAQUA_COMMAND_SET_POOL_HEATER = "set_pool_heater"
IAQUA_COMMAND_SET_POOL_PUMP = "set_pool_pump"
IAQUA_COMMAND_SET_SOLAR_HEATER = "set_solar_heater"
IAQUA_COMMAND_SET_SPA_HEATER = "set_spa_heater"
IAQUA_COMMAND_SET_SPA_PUMP = "set_spa_pump"
IAQUA_COMMAND_SET_TEMPS = "set_temps"

# HPM (heat pump) commands
IAQUA_COMMAND_ENABLE_DISABLE_HPM = "enable_disable_hpm"
IAQUA_COMMAND_SWITCH_HPM_MODE = "switch_hpm_mode"
IAQUA_COMMAND_SETPOINT_HPM_TEMP = "setpoint_hpm_temp"

# ICL (IntelliCenter Light) commands
IAQUA_COMMAND_ICL_ONOFF = "onoff_iclzone"
IAQUA_COMMAND_ICL_SET_COLOR = "set_iclzone_color"
IAQUA_COMMAND_ICL_SET_CUSTOM_COLOR = "define_iclzone_customcolor"

IAQUA_COMMAND_GET_VSP_SPEED = "get_vsp_speedauxinfo"
IAQUA_COMMAND_SET_VSP_SPEED = "enable_disable_pump_speedId"
IAQUA_COMMAND_GET_VSP_NAMES = "get_vsp_names"
IAQUA_COMMAND_GET_VSP_APPMODELSERIALS = "get_vsp_appmodelserials"
IAQUA_COMMAND_GET_MASTER_DEVICE_LIST = "get_master_device_list"

IAQUA_COMMAND_GET_SWC_CONFIG = "get_swc_config"
IAQUA_COMMAND_SET_SWC_CONFIG = "set_swc_config"
IAQUA_COMMAND_CONTROL_SWC_BOOST = "control_swc_boost"

# Seconds to wait after a failed VSP discovery; doubles up to the maximum.
IAQUA_VSP_DISCOVERY_RETRY_MIN = 30.0
IAQUA_VSP_DISCOVERY_RETRY_MAX = 3600.0

LOGGER = logging.getLogger("iaqualink.systems.iaqua")


_IAQUA_STATUS_MAP: dict[str, SystemStatus] = {
    IaquaSystemStatus.ONLINE: SystemStatus.ONLINE,
    IaquaSystemStatus.OFFLINE: SystemStatus.OFFLINE,
    IaquaSystemStatus.SERVICE: SystemStatus.SERVICE,
    IaquaSystemStatus.UNKNOWN: SystemStatus.UNKNOWN,
}


class IaquaSystem(AqualinkSystem):
    NAME = "iaqua"

    def __init__(self, aqualink: AqualinkClient, data: Payload):
        super().__init__(aqualink, data)

        self.system_type: IaquaSystemType | None = None
        self.temp_unit: IaquaTemperatureUnit | None = None
        # Re-evaluated from the home response on every update() call.
        # None = home response not yet parsed; True/False = last home response value.
        self._onetouch_supported: bool | None = None
        # VSP pump discovery runs once; False = not yet run.
        self._vsp_discovered: bool = False
        self._vsp_discovery_retry_delay: float = IAQUA_VSP_DISCOVERY_RETRY_MIN
        self._vsp_discovery_retry_at: float = 0.0
        # Re-evaluated from the home response on every update() call.
        self._swc_present: bool = False

    @property
    def is_vsp(self) -> bool:
        return self.data.get("isVSP") == "true"

    def __repr__(self) -> str:
        attrs = ["name", "serial", "data"]
        attrs = [f"{i}={getattr(self, i)!r}" for i in attrs]
        return f"{self.__class__.__name__}({' '.join(attrs)})"

    @property
    def has_swc(self) -> bool:
        """Whether this system has a paired salt water chlorinator."""
        return self._swc_present

    async def _send_session_request(
        self,
        command: str,
        params: Payload | None = None,
    ) -> httpx.Response:
        merged = {
            **(params or {}),
            "actionID": "command",
            "command": command,
            "serial": self.serial,
        }

        async def do_request() -> httpx.Response:
            request_params = {
                **merged,
                "sessionID": self.aqualink.client_id,
            }
            headers = {
                "Authorization": f"Bearer {self.aqualink.id_token}",
                "api_key": AQUALINK_API_KEY,
            }
            return await self.aqualink.send_request(
                IAQUA_SESSION_URL,
                params=request_params,
                headers=headers,
            )

        return await self._send_with_reauth_retry(do_request)

    async def _send_home_screen_request(self) -> httpx.Response:
        return await self._send_session_request(
            IAQUA_COMMAND_GET_HOME,
            {"attached_test": "true", "country": self.aqualink.country},
        )

    async def _send_devices_screen_request(self) -> httpx.Response:
        return await self._send_session_request(IAQUA_COMMAND_GET_DEVICES)

    async def _send_onetouch_screen_request(self) -> httpx.Response:
        return await self._send_session_request(IAQUA_COMMAND_GET_ONETOUCH)

    async def _refresh(self) -> None:
        # Only the home response determines system status; fetch and parse it
        # first so we can skip subsequent requests when the system is not ONLINE.
        r1 = await self._send_home_screen_request()
        self._parse_home_response(r1)
        if self.status is not SystemStatus.ONLINE:
            return

        r2 = await self._send_devices_screen_request()
        self._parse_devices_response(r2)

        if self._onetouch_supported:
            r3 = await self._send_onetouch_screen_request()
            self._parse_onetouch_response(r3)

        # ICL info embedded in get_devices response as icl_info_list;
        # parsed by _parse_devices_response. get_icl_info times out on hardware.

        # The flag is absent on some systems that do have a VSP, so only an
        # explicit "false" rules one out.
        if self.data.get("isVSP") != "false":
            if self._vsp_discovered:
                try:
                    await self._refresh_vsp_speeds()
                except AqualinkServiceException:
                    # VSP is an optional sub-system; a flaky VSP call must not
                    # poison the otherwise-healthy refresh() above. Skip and
                    # retry on the next refresh() cycle instead.
                    LOGGER.warning(
                        "VSP refresh failed for serial=%s; will retry next "
                        "refresh()",
                        mask_serial(self.serial),
                    )
            elif time.monotonic() >= self._vsp_discovery_retry_at:
                await self._discover_vsp_pumps()

        if self.has_swc:
            await self.get_swc_config()

    def _parse_home_response(self, response: httpx.Response) -> None:
        data = response.json()
        LOGGER.debug("Home body: %s", redact_value(data))

        home: dict = {}
        for x in data["home_screen"]:
            home.update(x)

        if swc_info := home.pop("swc_info", None):
            if isinstance(swc_info, dict):
                home["swc_pool_value"] = str(swc_info.get("swcPoolValue", ""))
                home["swc_pool_status"] = str(swc_info.get("swcPoolStatus", ""))
                home["swc_spa_value"] = str(swc_info.get("swcSpaValue", ""))
                home["swc_spa_status"] = str(swc_info.get("swcSpaStatus", ""))

        raw_status = home.get("status")
        self.status = _IAQUA_STATUS_MAP.get(
            raw_status or "", SystemStatus.UNKNOWN
        )
        LOGGER.debug(
            "Home parsed: serial=%s status=%s",
            mask_serial(self.serial),
            self.status.name,
        )
        if self.status is not SystemStatus.ONLINE:
            LOGGER.warning(
                "Status for system %s (%s) is %s.",
                mask_serial(self.serial),
                self.type,
                raw_status,
            )
            return

        if home["system_type"] == "":
            LOGGER.debug("Skipping home screen update with empty system_type.")
            return

        self._onetouch_supported = data.get("onetouch") == "true"

        try:
            self.system_type = IaquaSystemType(home["system_type"])
        except ValueError:
            LOGGER.warning(
                "Unknown system_type %r; ignoring.", home["system_type"]
            )

        try:
            self.temp_unit = IaquaTemperatureUnit(home["temp_scale"])
        except ValueError:
            LOGGER.warning(
                "Unknown temp_scale %r; ignoring.", home["temp_scale"]
            )

        # Presence per the protocol reference: the `swc_info` object
        # appearing and/or `swc_set_point` being non-empty. Checking only
        # `swc_set_point` would miss systems that send `swc_info` without it,
        # and treating an empty `swc_set_point` as "present" would be a
        # false positive.
        self._swc_present = bool(
            isinstance(swc_info, dict) and swc_info.get("isswcPresent")
        ) or bool(home.get("swc_set_point"))

        for name, device_class in _HOME_DEVICE_MAP.items():
            if name not in home:
                continue

            state = home[name]

            if name in self.devices:
                self.devices[name].data["state"] = state
            else:
                if device_class is IaquaSetPoint and not state:
                    continue
                self.devices[name] = device_class(
                    self, {"name": name, "state": state}
                )

        for prefix in ("pool", "spa"):
            sp_key = f"{prefix}_set_point"
            htr_key = f"{prefix}_heater"
            therm_key = f"{prefix}_thermostat"
            if (
                sp_key in self.devices
                and htr_key in self.devices
                and therm_key not in self.devices
            ):
                self.devices[therm_key] = IaquaClimate(
                    self, {"name": therm_key}
                )

        self._upsert_heatpump(home.get("heatpump_info"))

    def _parse_devices_response(self, response: httpx.Response) -> None:
        data = response.json()
        LOGGER.debug("Devices body: %s", redact_value(data))

        status = data["devices_screen"][0]["status"]
        if status in (IaquaSystemStatus.OFFLINE, IaquaSystemStatus.SERVICE, ""):
            LOGGER.warning(
                "Skipping device update for system %s (%s): devices_screen status is %s.",
                mask_serial(self.serial),
                self.type,
                status,
            )
            return

        for x in data["devices_screen"][3:]:
            for attr in next(iter(x.values())):
                if attr.get("state") == "NaN":
                    LOGGER.debug(
                        "Skipping devices screen update with NaN state."
                    )
                    return

        for x in data["devices_screen"][3:]:
            aux = next(iter(x.keys()))
            attrs = {"aux": aux.replace("aux_", ""), "name": aux}
            for y in next(iter(x.values())):
                attrs.update(y)

            if aux in self.devices:
                for dk, dv in attrs.items():
                    self.devices[aux].data[dk] = dv
            else:
                device_type = attrs.get("type", "0")
                label = attrs.get("label", "")
                if device_type == "2":
                    device_class = light_subtype_to_class[attrs["subtype"]]
                elif device_type == "1":
                    device_class = IaquaDimmableLight
                elif "LIGHT" in label:
                    device_class = IaquaLightSwitch
                else:
                    device_class = IaquaAuxSwitch
                self.devices[aux] = device_class(self, attrs)

        LOGGER.debug(
            "Devices parsed: serial=%s count=%d",
            mask_serial(self.serial),
            len(self.devices),
        )

        self._upsert_icl_zones(data.get("icl_info_list", []))

    async def set_switch(self, command: str) -> None:
        r = await self._send_session_request(command)
        self._parse_home_response(r)

    async def set_temps(self, temps: Payload) -> None:
        # Both pool and spa temperatures must be sent together in one request.
        # Seed args with current set-point values then apply the caller's override.
        args: Payload = {}
        i = 1
        if "spa_set_point" in self.devices:
            args[f"temp{i}"] = cast(
                IaquaSetPoint, self.devices["spa_set_point"]
            ).state
            i += 1
        args[f"temp{i}"] = cast(
            IaquaSetPoint, self.devices["pool_set_point"]
        ).state
        args.update(temps)

        r = await self._send_session_request(IAQUA_COMMAND_SET_TEMPS, args)
        self._parse_home_response(r)

    async def enable_disable_hpm(self, turn_on: bool) -> None:
        params: Payload = {"on_off_action": "on" if turn_on else "off"}
        r = await self._send_session_request(
            IAQUA_COMMAND_ENABLE_DISABLE_HPM, params
        )
        self._parse_hpm_command_response(r)

    async def switch_hpm_mode(self, mode: str) -> None:
        params: Payload = {"hpm_mode": mode}
        r = await self._send_session_request(
            IAQUA_COMMAND_SWITCH_HPM_MODE, params
        )
        self._parse_hpm_command_response(r)

    async def setpoint_hpm_temp(self, temps: Payload) -> None:
        # Unlike set_temps, only the changed key is sent — no seeding of the
        # other set points (confirmed from reference: "only parameters with
        # values > 0 are sent").
        r = await self._send_session_request(
            IAQUA_COMMAND_SETPOINT_HPM_TEMP, temps
        )
        self._parse_hpm_command_response(r)
        # poolchillsetpointtemp is never echoed back in any HPM response
        # (confirmed absent from reference, unlike poolheatSetPointTemp/
        # spaheatSetPointTemp) — invalidate rather than leave the pre-write
        # value looking current. current_value's existing ValueError/KeyError
        # handling turns an empty state into None for free.
        if (
            "poolchillsetpointtemp" in temps
            and "pool_chill_set_point" in self.devices
        ):
            self.devices["pool_chill_set_point"].data["state"] = ""

    def _parse_hpm_command_response(self, response: httpx.Response) -> None:
        data = response.json()
        LOGGER.debug("HPM command body: %s", redact_value(data))
        self._upsert_heatpump(data)

    def _upsert_device(
        self, name: str, device_class: type[IaquaDevice], data: Payload
    ) -> None:
        full_data = {"name": name, **data}
        if name in self.devices:
            self.devices[name].data.update(full_data)
        else:
            self.devices[name] = device_class(self, full_data)

    _HEATPUMP_DEVICE_NAMES: ClassVar[tuple[str, ...]] = (
        "heatpump",
        "heatpump_mode",
        "heatpump_status",
        "heatpump_alert",
    )

    def _upsert_heatpump(self, hp: dict[str, object] | None) -> None:
        if not hp:
            for name in self._HEATPUMP_DEVICE_NAMES:
                self.devices.pop(name, None)
            return

        # get_home's heatpump_info uses lowercase keys; the three HPM write
        # commands echo back the same data under HPMxxx-cased keys.
        if "isHPMPresent" in hp:
            present = hp.get("isHPMPresent")
            status = hp.get("HPMstatus")
            mode = hp.get("HPMmode")
            hpm_type = hp.get("HPMtype")
        else:
            present = hp.get("isheatpumpPresent")
            status = hp.get("heatpumpstatus")
            mode = hp.get("heatpumpmode")
            hpm_type = hp.get("heatpumptype")
        chill_available = hp.get("isChillAvailable")

        if not present:
            for name in self._HEATPUMP_DEVICE_NAMES:
                self.devices.pop(name, None)
            return

        self._upsert_device(
            "heatpump", IaquaHeatPump, {"state": status, "hpm_type": hpm_type}
        )
        self._upsert_device(
            "heatpump_status", IaquaHeatPumpStatusSensor, {"state": status}
        )
        if chill_available:
            self._upsert_device(
                "heatpump_mode", IaquaHeatPumpMode, {"state": mode}
            )
        else:
            self.devices.pop("heatpump_mode", None)
        # alert_message only appears on HPM command-response echoes, not in
        # get_home's heatpump_info — not observed in reference there.
        if "alert_message" in hp:
            alert = hp.get("alert_message")
            if alert:
                self._upsert_device(
                    "heatpump_alert",
                    IaquaHeatPumpAlertSensor,
                    {"state": alert},
                )
            else:
                self.devices.pop("heatpump_alert", None)

        # poolheatSetPointTemp/spaheatSetPointTemp only appear on HPM
        # command-echo responses, never in get_home's heatpump_info —
        # guarded by key presence so this is a no-op on the get_home path.
        # Only updates devices that already exist (created by
        # _parse_home_response); never creates one here, so an echoed
        # spaheatSetPointTemp on a pool-only system can't fabricate a
        # phantom spa_set_point device.
        for device_name, echo_key in (
            ("pool_set_point", "poolheatSetPointTemp"),
            ("spa_set_point", "spaheatSetPointTemp"),
        ):
            value = hp.get(echo_key)
            if value is not None and device_name in self.devices:
                self.devices[device_name].data["state"] = str(value)

    async def set_aux(self, aux: str) -> None:
        aux = IAQUA_COMMAND_SET_AUX + "_" + aux.removeprefix("aux_")
        r = await self._send_session_request(aux)
        self._parse_devices_response(r)

    async def set_light(self, data: Payload) -> None:
        r = await self._send_session_request(IAQUA_COMMAND_SET_LIGHT, data)
        self._parse_devices_response(r)

    def _parse_onetouch_response(self, response: httpx.Response) -> None:
        data = response.json()
        LOGGER.debug("OneTouch body: %s", redact_value(data))

        onetouch: dict = {}
        for x in data["onetouch_screen"]:
            onetouch.update(x)

        raw_ot_status = onetouch.get("status")
        if raw_ot_status in (
            IaquaSystemStatus.OFFLINE,
            IaquaSystemStatus.SERVICE,
            "",
        ):
            LOGGER.warning(
                "Skipping onetouch update for system %s (%s): onetouch_screen status is %s.",
                mask_serial(self.serial),
                self.type,
                raw_ot_status,
            )
            return

        onetouch_count = 0
        for name, val in onetouch.items():
            if not isinstance(val, list) or not name.startswith("onetouch_"):
                continue
            attrs = {"name": name}
            for y in val:
                attrs.update(y)
            if attrs.get("status") == IaquaBinaryState.OFF:
                self.devices.pop(name, None)
                continue
            onetouch_count += 1
            if name in self.devices:
                for dk, dv in attrs.items():
                    self.devices[name].data[dk] = dv
            else:
                self.devices[name] = IaquaOneTouchSwitch(self, attrs)

        LOGGER.debug(
            "OneTouch parsed: serial=%s count=%d",
            mask_serial(self.serial),
            onetouch_count,
        )

    async def set_onetouch(self, name: str) -> None:
        cmd = IAQUA_COMMAND_SET_ONETOUCH + "_" + name.removeprefix("onetouch_")
        r = await self._send_session_request(cmd)
        self._parse_onetouch_response(r)

    def _upsert_icl_zones(self, icl_zones: list[dict[str, object]]) -> None:
        for zone_data in icl_zones:
            zone_id = zone_data.get("zoneId")
            if zone_id is None:
                continue
            device_name = f"icl_zone_{zone_id}"
            if zone_data.get("zoneStatus") == IaquaZoneStatus.ABSENT:
                self.devices.pop(device_name, None)
                continue
            device_data = {
                k: str(v) if v is not None else "" for k, v in zone_data.items()
            }
            if device_name in self.devices:
                self.devices[device_name].data.update(device_data)
            else:
                self.devices[device_name] = IaquaIclLight(self, device_data)

    def _parse_icl_info_response(self, response: httpx.Response) -> None:
        data = response.json()
        LOGGER.debug("ICL info body: %s", data)
        self._upsert_icl_zones(data.get("icl_info_list", []))

    async def icl_zone_on_off(self, zone_id: int, turn_on: bool) -> None:
        params: Payload = {
            "zone_id": str(zone_id),
            "on_off_action": "on" if turn_on else "off",
        }
        r = await self._send_session_request(IAQUA_COMMAND_ICL_ONOFF, params)
        self._parse_icl_info_response(r)

    async def icl_set_color(
        self, zone_id: int, color_id: int, dim_level: int = 100
    ) -> None:
        params: Payload = {
            "zone_id": str(zone_id),
            "color_id": str(color_id),
            "dim_level": str(dim_level),
        }
        r = await self._send_session_request(
            IAQUA_COMMAND_ICL_SET_COLOR, params
        )
        self._parse_icl_info_response(r)

    async def icl_set_brightness(self, zone_id: int, dim_level: int) -> None:
        # set_iclzone_color (not set_iclzone_dim) is the correct command for
        # brightness-only changes — the app uses set_iclzone_color for both
        # color and brightness adjustment; set_iclzone_dim is never exercised
        # by any observed app UI path.
        params: Payload = {
            "zone_id": str(zone_id),
            "dim_level": str(dim_level),
        }
        r = await self._send_session_request(
            IAQUA_COMMAND_ICL_SET_COLOR, params
        )
        self._parse_icl_info_response(r)

    def _parse_icl_custom_color_response(
        self, response: httpx.Response
    ) -> None:
        data = response.json()
        LOGGER.debug("ICL custom color body: %s", data)

        zone_id = data.get("zone_id")
        if zone_id is None:
            return

        device_name = f"icl_zone_{zone_id}"
        if device_name not in self.devices:
            return

        for key in ("red_val", "green_val", "blue_val", "white_val"):
            val = data.get(key)
            if val is not None:
                self.devices[device_name].data[key] = str(val)
        self.devices[device_name].data["zoneColor"] = str(ICL_CUSTOM_COLOR_ID)
        self.devices[device_name].data["zoneColorVal"] = ICL_CUSTOM_COLOR_NAME

    async def icl_set_custom_color(
        self, zone_id: int, red: int, green: int, blue: int, white: int = 0
    ) -> None:
        params: Payload = {
            "zone_id": str(zone_id),
            "red_val": str(red),
            "green_val": str(green),
            "blue_val": str(blue),
            "white_val": str(white),
        }
        r = await self._send_session_request(
            IAQUA_COMMAND_ICL_SET_CUSTOM_COLOR, params
        )
        self._parse_icl_custom_color_response(r)

    async def get_vsp_speed(self, slot_id: int = 1) -> Payload:
        r = await self._send_session_request(
            IAQUA_COMMAND_GET_VSP_SPEED, {"slot_id": str(slot_id)}
        )
        data = r.json()
        LOGGER.debug("VSP speed body: %s", redact_value(data))
        return data

    async def set_vsp_speed(self, speed_id: int, slot_id: int = 1) -> Payload:
        r = await self._send_session_request(
            IAQUA_COMMAND_SET_VSP_SPEED,
            {
                "slot_id": str(slot_id),
                "speed_id": str(speed_id),
                "on_off_action": "on",
            },
        )
        data = r.json()
        LOGGER.debug("VSP set speed body: %s", redact_value(data))
        return data

    async def stop_vsp_pump(self, slot_id: int = 1) -> Payload:
        r = await self._send_session_request(
            IAQUA_COMMAND_SET_VSP_SPEED,
            {
                "slot_id": str(slot_id),
                "speed_id": "1",  # ignored by server when on_off_action="off"
                "on_off_action": "off",
            },
        )
        data = r.json()
        LOGGER.debug("VSP stop pump body: %s", redact_value(data))
        return data

    async def get_vsp_names(self) -> Payload:
        r = await self._send_session_request(IAQUA_COMMAND_GET_VSP_NAMES)
        data = r.json()
        LOGGER.debug("VSP names body: %s", redact_value(data))
        return data

    async def get_vsp_appmodelserials(self) -> Payload:
        r = await self._send_session_request(
            IAQUA_COMMAND_GET_VSP_APPMODELSERIALS
        )
        data = r.json()
        LOGGER.debug("VSP appmodelserials body: %s", redact_value(data))
        return data

    async def get_master_device_list(self) -> Payload:
        r = await self._send_session_request(
            IAQUA_COMMAND_GET_MASTER_DEVICE_LIST
        )
        data = r.json()
        LOGGER.debug("Master device list body: %s", redact_value(data))
        return data

    async def _discover_vsp_pumps(self) -> None:
        """Run VSP discovery; on failure, back off before the next attempt."""
        try:
            await self._refresh_vsp_pumps()
        except (
            AqualinkServiceException,
            KeyError,
            TypeError,
            ValueError,
        ) as e:
            delay = self._vsp_discovery_retry_delay
            self._vsp_discovery_retry_at = time.monotonic() + delay
            self._vsp_discovery_retry_delay = min(
                delay * 2, IAQUA_VSP_DISCOVERY_RETRY_MAX
            )
            LOGGER.warning(
                "VSP discovery failed for serial=%s (%s); will retry in %d "
                "seconds",
                mask_serial(self.serial),
                type(e).__name__,
                delay,
            )

    async def _refresh_vsp_pumps(self) -> None:
        try:
            names_data = await self.get_vsp_names()
        except AqualinkServiceException as e:
            if (
                not self.is_vsp
                and e.response is not None
                and e.response.status_code == httpx.codes.BAD_REQUEST
            ):
                # The command is rejected, not failing: no VSP support here.
                LOGGER.debug(
                    "VSP commands not supported for serial=%s",
                    mask_serial(self.serial),
                )
                self._vsp_discovered = True
                return
            raise
        name_map: dict[int, str] = {
            int(p["pumpId"]): str(p["pumpName"])
            for p in names_data.get("vsp_names", [])
        }

        # Primary: master device list — per-device isVSP flag identifies slots
        try:
            mdl_data = await self.get_master_device_list()
        except AqualinkServiceUnauthorizedException:
            raise
        except AqualinkServiceException:
            # Some systems answer this command with 400 Bad Request.
            LOGGER.debug(
                "get_master_device_list failed for serial=%s; falling back "
                "to get_vsp_appmodelserials",
                mask_serial(self.serial),
            )
            mdl_data = {}
        count, total_count = mdl_data.get("count"), mdl_data.get("totalCount")
        if (
            isinstance(count, int)
            and isinstance(total_count, int)
            and count < total_count
        ):
            LOGGER.warning(
                "get_master_device_list returned a partial page (count=%d "
                "totalCount=%d) for serial=%s; VSP pumps beyond page 1 may "
                "be missed",
                count,
                total_count,
                mask_serial(self.serial),
            )
        vsp_slots: list[tuple[int, str]] = [
            (int(d["id"]), str(d.get("name", "")))
            for d in mdl_data.get("deviceList", [])
            if d.get("isVSP") == "true"
        ]

        # Fallback: appmodelserials when master list yields no VSP devices
        if not vsp_slots:
            serials_data = await self.get_vsp_appmodelserials()
            vsp_slots = [
                (int(p["pumpId"]), "")
                for p in serials_data.get("vsp_app_model_serials", [])
                # Every slot is listed; appId 0 means "Not Installed".
                if p.get("appId") != 0
            ]

        for pump_id, mdl_name in vsp_slots:
            device_name = f"vsp_pump_{pump_id}"
            if device_name in self.devices:
                continue
            label = name_map.get(pump_id, mdl_name or f"VSP Pump {pump_id}")
            data: Payload = {
                "name": device_name,
                "state": "0",
                "label": label,
                "slot_id": str(pump_id),
            }
            device = IaquaVSPump(self, data)
            await device.fetch_speed()
            self.devices[device_name] = device
            LOGGER.debug(
                "VSP pump discovered: serial=%s slot=%d name=%r",
                mask_serial(self.serial),
                pump_id,
                label,
            )

        self._vsp_discovered = True

    async def _refresh_vsp_speeds(self) -> None:
        for device in self.devices.values():
            if isinstance(device, IaquaVSPump):
                await device.fetch_speed()

    async def get_swc_config(self) -> None:
        r = await self._send_session_request(IAQUA_COMMAND_GET_SWC_CONFIG)
        self._parse_swc_config_response(r)

    def _parse_swc_config_response(self, response: httpx.Response) -> None:
        data = response.json()
        LOGGER.debug("SWC config body: %s", redact_value(data))

        if "swc_boost" in self.devices:
            boost_on = data.get("boostStatus") in (
                IaquaBoostStatus.ON,
                IaquaBoostStatus.PAUSED,
            )
            self.devices["swc_boost"].data["state"] = (
                IaquaBinaryState.ON if boost_on else IaquaBinaryState.OFF
            )

            for device_key, device_class in _SWC_BOOST_BUTTON_MAP:
                if device_key not in self.devices:
                    self.devices[device_key] = device_class(
                        self, {"name": device_key}
                    )

        for device_key, data_key, device_class in _SWC_CONFIG_DEVICE_MAP:
            if (raw := data.get(data_key)) is None:
                continue
            # boostDipSwitch uses "on"/"off" — normalize to IaquaBinaryState
            if device_class is IaquaBinarySensor:
                state = (
                    IaquaBinaryState.ON if raw == "on" else IaquaBinaryState.OFF
                )
            else:
                state = str(raw)
            if device_key in self.devices:
                self.devices[device_key].data["state"] = state
            else:
                self.devices[device_key] = device_class(
                    self, {"name": device_key, "state": state}
                )

    async def set_swc_config(self, pool_sp: int, spa_sp: int) -> None:
        r = await self._send_session_request(
            IAQUA_COMMAND_SET_SWC_CONFIG,
            {"poolswcsp": pool_sp, "spaswcsp": spa_sp},
        )
        self._parse_swc_config_response(r)

    async def control_swc_boost(
        self,
        control: IaquaBoostControl | str,
        boosthrs: int | None = None,
        boostmode: IaquaBoostMode | str | None = None,
    ) -> None:
        """Validated entry point for all 4 boost actions — this is the
        method a CLI command or Home Assistant custom action calls
        directly. `start` requires both `boosthrs` and `boostmode`; the
        other 3 actions accept them optionally (the app echoes the
        last-known values on those too, but the server doesn't need them)."""
        try:
            control = IaquaBoostControl(control)
        except ValueError as exc:
            options = ", ".join(IaquaBoostControl)
            raise AqualinkInvalidParameterException(
                f"{control!r} isn't a valid boost control ({options})."
            ) from exc

        if boosthrs is not None and not 1 <= boosthrs <= 24:
            raise AqualinkInvalidParameterException(
                f"{boosthrs} is out of range (1-24)."
            )

        if boostmode is not None:
            try:
                boostmode = IaquaBoostMode(boostmode)
            except ValueError as exc:
                options = ", ".join(IaquaBoostMode)
                raise AqualinkInvalidParameterException(
                    f"{boostmode!r} isn't a valid boost mode ({options})."
                ) from exc

        if control is IaquaBoostControl.START and (
            boosthrs is None or boostmode is None
        ):
            raise AqualinkInvalidParameterException(
                "Starting a boost requires both boosthrs and boostmode."
            )

        params: Payload = {"boostcontrol": control}
        if boosthrs is not None:
            params["boosthrs"] = boosthrs
        if boostmode is not None:
            params["boostmode"] = boostmode
        r = await self._send_session_request(
            IAQUA_COMMAND_CONTROL_SWC_BOOST, params
        )
        self._parse_swc_config_response(r)
