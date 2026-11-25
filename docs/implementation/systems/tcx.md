# TCX Implementation Notes

Implementation details for the TCX system (`device_type: "tcx"`). For the wire-level protocol, see [Protocol Reference: TCX](../../reference/systems/tcx.md).

## Overview

| Property | Value |
|----------|-------|
| `device_type` | `tcx` |
| API host | `prod.zodiac-io.com` (REST), `prod-socket.zodiac-io.com` (WS) |
| Authentication | JWT `IdToken` (Bearer on REST; bare on WS) |
| Update call | WS state subscription (primary, auto-started); main shadow (`GET /devices/v2/{serial}/shadow`) as a one-shot bootstrap/fallback |
| State updates | WS `StateController` command frames |
| Python class | `TcxSystem` in `src/iaqualink/systems/tcx/system.py` |

## System Status Lifecycle

Status is derived from two fields in `state.reported`:

1. `systemMode` — checked first; values `3` or `4` → `SERVICE` (remote control disabled)
2. `aws.status` — string-mapped to `SystemStatus`

### Status mapping

| Condition | `SystemStatus` |
|-----------|----------------|
| `systemMode` = `3` or `4` | `SERVICE` |
| `aws.status` = `"connected"` | `CONNECTED` |
| `aws.status` = `"disconnected"` | `DISCONNECTED` |
| `aws.status` = `"online"` | `ONLINE` |
| `aws.status` = `"offline"` | `OFFLINE` |
| `aws.status` = `"unknown"` | `UNKNOWN` |
| `aws.status` = `"service"` | `SERVICE` |
| `aws.status` = `"firmware_update"` | `FIRMWARE_UPDATE` |
| `aws.status` absent or empty | `UNKNOWN` |
| unrecognised value | `UNKNOWN` |

Note: `reported` is an AWS IoT device shadow — its fields are the device's *last known* values and persist unchanged after it disconnects, not live telemetry. A `DISCONNECTED` system alongside fully populated device values is therefore expected: those are the shadow's last-reported readings from before the device went offline, not fresh data. Live-verified against a real tcx account whose device had been offline for several weeks — `aws.status`'s own last-change timestamp and every device field's metadata timestamp landed in the same multi-week-old window.

### Request-level status

| Condition | `SystemStatus` |
|-----------|----------------|
| Network / HTTP error (non-401) | `DISCONNECTED` |
| HTTP 429 (throttled) | `UNKNOWN` |

## Device Inventory

### From main shadow (`state.reported`)

| Shadow key | Python class | Base type | Notes |
|---|---|---|---|
| `water` | `TcxWaterSensor` | `AqualinkSensor` | Value empty when `us` ≠ `VALID` |
| `air` | `TcxAirSensor` | `AqualinkSensor` | Confirmed `pib0`-namespace object, same shape as `water`/`solar` (`value`/`us`/`fr`) — see "Air sensor" below |
| `filt0` | `TcxFilterPump` | `AqualinkSwitch` | `is_on` reads `filt0.st`; writes target `pool.st` instead — see "Filter pump write target" below |
| `ecm0` | `TcxVariableSpeedPump` | `AqualinkFan` | Presets from `spdList`; speed % mapped to `minSpd`–`maxSpd` |
| `ecm0.minSpd`/`maxSpd`/`prmSpd`/`frzSpd`/`prmDur` (synthetic keys `ecm0_minSpd` etc.) | `TcxVspMinSpeed`/`TcxVspMaxSpeed`/`TcxVspPrimingSpeed`/`TcxVspFreezeProtectSpeed`/`TcxVspPrimingDuration` | `AqualinkNumber` | Writable, namespace `vsp` — see "VSP speed/duration set points" below |
| `aux0`…`auxN` | `TcxAuxSwitch` or `TcxAuxLight` | `AqualinkSwitch` / `AqualinkLight` | Discovered dynamically by key pattern `aux[0-9]+`; `TcxAuxLight` when `et` is `JL`/`IB`/`PSS`/`HU` (color-capable — see `LightType`), else `TcxAuxSwitch` |
| `TspBdy0` | `TcxClimate` | `AqualinkClimate` | Uppercase T — wire-level invariant |
| `TspBdy0.waterTempSet` (synthetic key `TspBdy0_water`) | `TcxWaterSetPoint` | `AqualinkNumber` | Writable — duplicates `TcxClimate.target_temperature` as a standalone Number, see "Solar heater set point" below |
| `TspBdy0.solarTempSet` (synthetic key `TspBdy0_solar`) | `TcxSolarSetPoint` | `AqualinkNumber` | Writable — see "Solar heater set point" below |
| `lvh1` | `TcxHeaterStatusSensor` | `AqualinkSensor` | Read-only heater-tile status, translated from `en`; label hardcoded to "Low Voltage Heater Status" — see "Heater tile (`lvh1`)" below |
| `lvh1` (synthetic key `lvh1_enable`) | `TcxHeaterEnableSwitch` | `AqualinkSwitch` | Enable/disable via `app` ("HEAT"/"OFF") — sibling of `TcxHeaterStatusSensor`, same source dict; label hardcoded to "Low Voltage Heater" |
| `aux0.fp` (synthetic key `aux0_fp`) | `TcxAuxFreezeProtectSwitch` | `AqualinkSwitch` | Freeze-protect toggle, aux0-only (singleton) — see "Aux freeze protect" below |
| `freezeSP` | `TcxFreezeSetPoint` | `AqualinkNumber` | Top-level field, not nested under any device object — see "Freeze-protection set point" below |
| `swc0` | `TcxChlorinatorBoost` | `AqualinkSwitch` | Exposes boost on/off only |
| `solar` | `TcxSolarSensor` | `AqualinkSensor` | Solar temperature |
| `jva1`…`jvaN` | `TcxJvaSwitch` | `AqualinkSwitch` | Discovered dynamically by key pattern `jva[0-9]+`; write path inferred, never wire-confirmed — see "JVA valves" below |

### Feature-circuit / ZigBee discovery (WS-driven)

`TcxFeatureCircuit` (one per `fcr[N]` key) and `TcxZigbeeSwitch` (one per top-level `auxz[N]` key) used to be discovered from dedicated REST sub-shadow responses (`_fea`, `_zig`). That REST sub-shadow fetch (`/devices/v1/{serial}{suffix}/shadow`, one GET per active suffix reported under `state.reported.equipment`) is **confirmed non-functional against real hardware** and has been removed.

`_parse_fea_sub_shadow`/`_parse_zig_sub_shadow` now run unconditionally against whatever reported tree `_apply_reported_state` sees — the REST main shadow, a WS Authorization full-state ack, or a WS delta merged onto the cached tree. Both guard on their own key patterns, so this is a safe no-op when the data isn't present.

- **ZigBee (confirmed):** `_parse_zig_sub_shadow` scans for top-level `auxz[0-9]+` keys — this is the real wire shape, confirmed by live wire capture and protocol research (see "ZigBee device location" in the protocol reference's "Not Observed" table, now resolved). The `_zig` sub-shadow's `zig` key itself (radio-module scalar status, not a device) is intentionally left unparsed. The WS Authorization payload's `"zig"` namespace reliably carries this — no client-side subscribe/trigger-fetch step is needed (see "Sub-shadow delivery over WS" below).
- **Feature circuits (confirmed):** `_parse_fea_sub_shadow` scans for `fcr[0-9]+` keys — the real wire shape, confirmed by live wire capture (previously assumed `feaCircuit[N]`, which does not match real hardware; see Deltas #6a).

#### Sub-shadow delivery over WS

The reference app's raw-MQTT flow gates each sub-shadow (including `_zig`) behind an `equipment.<name>` presence flag in the main shadow, then explicitly subscribes to that sub-shadow's `get/accepted`/`update/accepted` topics and publishes an empty payload to `get` to trigger the first fetch (see "MQTT Topics" in the protocol reference). This library does not replicate that flow: it only talks to the WS gateway (`TcxStateSubscription`/`WsStateSubscription`), whose `Authorization` full-state frame already delivers a fixed set of ~8 namespaces — including `zig` — unconditionally merged into one flat `reported` dict (`ws.py`'s `_reported_from_payload`), confirmed by live wire capture with no app-equivalent subscribe step taken by this client. Live updates after the initial full state ride the same generic `StateStreamer`/`DataStreamer`/`EventStreamer` delta-push path already used by every other namespace — no ZigBee-specific subscription code is needed. Whether that generic delta-frame payload shape (as opposed to the confirmed Authorization full-state shape) is namespace-keyed or flat has not been directly observed for *any* namespace (see Deltas table); `_reported_from_payload` supports both, so either resolves correctly if/when confirmed.

The `_filt`/`_ecm` sub-shadow responses used to additionally enrich `filt0`/`ecm0` device data with fields beyond what the main shadow's `reported.filt0`/`reported.ecm0` carries. That enrichment had no safe equivalent once the REST fetch was removed (the sub-shadow response's own document root *was* the flat filt0/ecm0 field set, a different shape than the nested `reported.filt0`/`reported.ecm0` the main shadow and `_update_devices()` use) and was dropped rather than reintroduced. `_update_devices()`'s existing handling of `reported.filt0`/`reported.ecm0` still picks up whatever fields land there via the main shadow or WS.

`_sched`, `_pib0`, `_scene` sub-shadows were fetched but never parsed into devices even before this change — no functionality is lost there.

## Design Decisions

### WebSocket-primary reads and writes

Per the reference app, REST shadow GET is only a one-shot online/offline status check on the system list screen — it is not part of the live data flow, and commands are issued over WebSocket. `TcxSystem` mixes in `TcxStateSubscription` (`src/iaqualink/systems/tcx/ws.py`), built on the shared `WsStateSubscription` engine (`src/iaqualink/utils/websockets.py`, also used by `cyclobat`'s `RobotStateSubscription`):

- `_refresh()` calls `_ws_refresh_gate()`, which auto-starts the WS subscription (idempotent — a no-op once a live task exists) and skips the REST fetch while `_ws_state_fresh()` is true. `AqualinkClient.close()` stops any subscriptions it auto-started (systems register themselves with the client on `start_ws_subscription()`), so a consumer that never calls `stop_ws_subscription()` itself doesn't leak a background task + connection.
- All 22 write methods (`set_filter_pump`, `set_aux`, `set_heat_enabled`, `set_water_temp_setpoint`, `set_solar_temp_setpoint`, `set_swc_boost`, `set_vsp_speed`, `set_vsp_min_speed`, `set_vsp_max_speed`, `set_vsp_priming_speed`, `set_vsp_freeze_protect_speed`, `set_vsp_priming_duration`, `set_vsp_speeds_list`, `set_feature_circuit_state`, `set_zigbee_state`, `set_jva_state`, `set_lvh_app_type`, `set_aux_light`, `reset_aux_light`, `set_aux_setup`, `set_aux_freeze_protect`, `set_freeze_set_point`) send WS `StateController` command frames (`service`/`namespace`/`action`/`target`/`payload`) instead of REST POST. Writes are fire-and-forget (best-effort ack, no synchronous error) — wire-level errors are signaled asynchronously via `ErrorStreamer`, not yet wired into an exception on the calling command.

This start/stop lifecycle binding (tied to `_refresh()` calls and client close) is a library design choice, not observed from the reference app — no vendor evidence documents the reference app's actual WS session lifetime.

Unlike cyclobat, tcx has no "robot" wrapper concept in its shadow — the reported tree is flat and multi-key across ~9 namespaces (see the protocol reference) — so `TcxStateSubscription` implements the generic engine's hooks directly against the whole reported tree rather than drilling into a sub-object.

**Confirmed from live wire traffic:** the Authorization full-state payload is namespace-keyed — `{<ns>: {"state": {"reported": {...}}, "metadata": {...}, "version": N, "timestamp": T}, ...}` for namespaces `main`, `filt`, `ecm`, `pib0`, `zig`, `fea`, `sched`, `scene` — not a single flat `payload["state"]["reported"]` as originally assumed. `_reported_from_payload()` (`src/iaqualink/systems/tcx/ws.py`) merges every namespace's `reported` tree into one flat dict before handing it to `_apply_reported_state`, matching what `_update_devices`/`_parse_fea_sub_shadow`/`_parse_zig_sub_shadow` expect. Before this fix, the mismatch meant `_ws_full_state_from_frame` always returned `None`: the WS push was silently dropped, `_ws_state_fresh()` never became true, and `_refresh()` fell back to REST every time despite auto-starting the subscription — live-verified against real hardware (device count went from 1 to 7 after the fix).

**Still unconfirmed** (see Deltas table below): the `StateStreamer`/`DataStreamer`/`EventStreamer` delta payload shape (not directly observed — `_reported_from_payload()` supports both the flat and namespace-keyed shapes defensively), and per-action WS command payload field shapes.

### Shadow URL versions

TCX main shadow reads use `/devices/v2/` (spec §Shadow Endpoints). All writes use `/devices/v2/`. Sub-shadow reads (`/devices/v1/` with the suffixed serial) are no longer issued by this library — see "Feature-circuit / ZigBee discovery" above.

### HMAC signature on main shadow GET

The main shadow GET (`/devices/v2/{serial}/shadow`) requires `?signature={sig}` or the request is rejected with `400 BAD_REQUEST` (`"missing signature"`). `sig` is `sign([serial.upper(), user_id], AQUALINK_API_SIGNING_KEY)` — the same HMAC-SHA1 helper and signing key used for device discovery, with `[serial.upper(), user_id]` as the message parts. Writes (`POST`) do not require a signature.

### Temperature unit

`state.reported.tempSetting` encodes unit: `0` = °C, `1` = °F. The implementation reads this field and stores it on `TcxSystem.temp_unit`. Default is `"F"` if the field is absent.

### Temperature wire scaling (tenths of a degree)

Confirmed from live wire capture: `waterTempSet`, `water.value`, `solar.value`, `air.value`, `freezeSP`, and `lowAirSP` are all tenths of the active display unit (whichever `tempSetting` selects), not whole degrees. `freezeSP=33` and `lowAirSP=128` only make sense as `3.3`/`12.8` (freeze protection and a low-air cutoff near freezing/mild), not `33`/`128`; `waterTempSet` and `water.value` agreeing at raw `283` only makes sense as `28.3°C` for both, not `283°C`. `_wire_temp_to_display()`/`_display_temp_to_wire()` (`src/iaqualink/systems/tcx/device.py`) convert on read (`TcxWaterSensor.value`, `TcxSolarSensor.value`, `TcxAirSensor.value`, `TcxClimate.target_temperature`) and on write (`TcxClimate._set_temperature`, before calling `TcxSystem.set_water_temp_setpoint`, which stays a raw passthrough like every other `set_*` system method). `TcxClimate.min_temp`/`max_temp` are unaffected — they're whole-degree display bounds, not wire values.

### Air sensor (`TcxAirSensor`)

`air` lives under the `pib0` namespace, same shape as `water`/`solar` (`value`/`us`/`fr`/`en`/`cp`/`zn`) — not the top-level `airTemp`/`airSnsr` scalars originally assumed, which don't appear on real hardware (see delta #9). `TcxAirSensor.value` applies the same tenths-of-a-degree scaling and the same `us`-gating convention as `TcxWaterSensor`/`TcxSolarSensor`, gating on `us == 1` (the only value confirmed live for this field — the rest of the Water/Solar Status enum's value space hasn't been exercised for `air`, so it isn't tied to either enum directly). An unrelated `hubAir`/`airSnsr` pair at the main-namespace level remains unmodeled.

### JVA valves

`jva1`/`jva2` (JVA valve actuators) live under the `pib0` namespace on real hardware — confirmed via live wire capture, and the reference doc already has an accurate, decompiled-source-derived schema for them (`### jva1 / jva2 (JVA Valve Actuators)`). They were never wired into `_update_devices()`; now discovered dynamically by key pattern `jva[0-9]+`, matching the existing `aux[0-9]+` loop exactly, and modeled as `TcxJvaSwitch` (on/off via `st`).

No "PIB" command entries exist anywhere in the reference doc's Command Reference section, despite "PIB" being a listed namespace — so `set_jva_state`'s namespace/action (`NAMESPACE_PIB`/`"setJvaState"`) is inferred, following the `"set<Thing>State"` convention every other single-purpose namespace's toggle action uses. Never wire-confirmed; same inference precedent as `set_vsp_speed` (Delta #8). Not exercised against real hardware — covered by mocked tests only.

Two related `pib0`-namespace sub-objects are deliberately **not** modeled: `spare` (not confirmed to be in active use on any observed hardware — live value is a `-1311` sentinel with an undocumented `us=0` status, and the reference doc has only a one-line stub, no confirmed sub-object schema) and `pib0`'s own board-identity metadata (`sn`/`vr`/`pibConfig`/`app`) — consistent with the earlier decision not to model the `zig` namespace's own radio-metadata block as a device.

### Heater tile (`lvh1`)

`lvh1` ("light/valve/heater 1", the pib0-namespace heater-tile object — see protocol reference) is modeled as **two sibling devices**, not folded into `TcxClimate`: `TcxHeaterStatusSensor` (`AqualinkSensor`, canonical key `lvh1`) and `TcxHeaterEnableSwitch` (`AqualinkSwitch`, synthetic key `lvh1_enable`), both built from the same `reported["lvh1"]` dict in `_update_devices()` — the same synthetic-sibling technique already used for `ecm0`/`ecm0_minSpd` etc.

This mirrors `iaqua`'s existing pattern exactly: `IaquaClimate` is a pure façade over three *separate* sibling devices (`{type}_set_point`/`{type}_heater`/`{type}_temp`) and heater-equipment enable/status lives in its own `IaquaHeater`/`IaquaHeatPumpStatusSensor` devices, never inside the Climate entity. `lvh1` has no setpoint field of its own (`TspBdy0.waterTempSet` is the only setpoint on tcx), so it structurally can't be a `Climate` — it's the tcx analog of `IaquaHeater`/`IaquaHeatPumpStatusSensor`, sitting beside the existing `TcxClimate` (which owns `TspBdy0`).

`lvh1.en` is a *ranged* code (`0` → off, `1`–`5` → standby, `6` → heating, `≥7` → off), not a 1:1 wire code — `_lvh1_en_to_status()` (`src/iaqualink/systems/tcx/device.py`) classifies it directly into `"off"`/`"standby"`/`"heating"`, rather than using `AqualinkSensor.value_enum` (which does an exact-membership `cls(value)` lookup, e.g. `IaquaHeatPumpStatusSensor`'s pattern — doesn't fit a range).

`TcxHeaterEnableSwitch.is_on` reads `lvh1.app == "HEAT"`; `turn_on`/`turn_off` call the new `set_lvh_app_type(enabled)` (`"setLvhAppType"`, `NAMESPACE_TCX`) — a separate wire path from `TcxClimate.turn_on`/`turn_off`, which calls `set_heat_enabled` against `TspBdy0.heatEnabled`. Both toggle "is the heater enabled" from the user's perspective but through different shadow objects; neither has been observed live to confirm whether they're kept in sync by the controller or are independent. For the same reason `TcxClimate.hvac_action` is `None` rather than derived from `lvh1.en`: until the link between `lvh1` and `TspBdy0` is confirmed, `lvh1` activity can't be attributed to the climate entity. `hvac_mode` follows `heatEnabled` (`OFF`/`HEAT`).

Both devices' `label` is **hardcoded** ("Low Voltage Heater" / "Low Voltage Heater Status") rather than falling back to `lvh1.fr` like most other TCX devices. Live wire capture shows `fr` set to the generic "Lvh 1" on real hardware; since both sibling devices read `fr` off the same source dict, a `fr`-based label would make the switch and the status sensor indistinguishable in any device listing (both showing "Lvh 1").

### Aux light control (`TcxAuxLight`)

`aux0`…`auxN` entries are split by `aux[N].et` (`LightType` enum): `JL`/`IB`/`PSS`/`HU` (real color lights) dispatch to `TcxAuxLight` (`AqualinkLight`); `WL` (white light, non-color) and anything without `et` stay `TcxAuxSwitch`. `LightType` already existed in `enums.py`, unused, before this change.

`TcxAuxLight.is_on`/`turn_on`/`turn_off` reuse the existing, already-confirmed `set_aux(name, state)` (`aux0.st`) — same mechanism as `TcxAuxSwitch`. Color control is now named-effect based, mirroring iaqua's `IaquaColorLight*` pattern: `_TCX_LIGHT_COLORS` (`src/iaqualink/systems/tcx/device.py`) maps each color-capable `LightType` (`JL`/`PSS`/`IB`/`HU`) to its own fixed, ordered color-name tuple, confirmed via external protocol research against TCX's own equipment types (not borrowed from iaqua's unrelated per-brand lists, which are keyed on a different platform's `subtype` codes and don't line up 1:1 — e.g. TCX's `HU` "Hayward Universal ColorLogic" has no iaqua equivalent at all). The wire index (`cmdClr`/`currClr`/`rstClr`) is 1-based against list position. `effect`/`effect_list` are backed by this mapping; `current_color_index`/`set_color_index()` remain available for callers that want the raw index directly. Unlike iaqua's `IaquaColorLight.effect` (which can only report on/off — the iaqua API has no readback path), TCX's `currClr` field means `effect` reports the actual active color name.

`set_color_index()` calls `set_aux_light` (`"setAuxLight"`, `NAMESPACE_PIB`, `{name: {"cmdClr": index}}`). `reset_color()` calls `reset_aux_light` (`"setAuxResetColor"`, `NAMESPACE_PIB`, `{name: {"rstClr": index}}`) with the *current* color index — confirmed wire behavior re-selects the already-active color rather than clearing one, so `reset_color()` is a no-op when `current_color_index` is unknown (nothing to re-select). Both actions were originally modeled under `NAMESPACE_TCX` with an empty `reset_aux_light` payload; both were corrected once external protocol research confirmed the `pib` namespace and the `rstClr` payload shape.

### Aux freeze protect (`TcxAuxFreezeProtectSwitch`)

Scoped to **aux0 only**, not generic across `aux[N]`. The wire action name is `setIsAux0FreezeProtect` — unlike the genuinely generic per-aux actions (`setAuxState`, `setAuxLight`, `setAuxResetColor`, `setAuxSetup`, all of which take whichever aux key is in the payload), this one has `"Aux0"` baked directly into the action name itself, indicating freeze protect is a real hardware feature of the aux0 relay specifically, not a capability every auxN has.

When `reported.aux0.fp` is present, `_update_devices()` registers a fixed synthetic `aux0_fp` key dispatched to `TcxAuxFreezeProtectSwitch` (`AqualinkSwitch`) — same singleton-sibling technique as `lvh1`/`lvh1_enable` above (fixed key, not name-derived). `is_on` reads `fp`; `turn_on`/`turn_off` call `set_aux_freeze_protect(enabled)` (`"setIsAux0FreezeProtect"`, `NAMESPACE_TCX`, `{"aux0": {"fp": enabled}}`) — no aux-name parameter, since the target is always aux0. `fp` present on any other `aux[N]` is intentionally ignored.

### Aux setup (`set_aux_setup`)

`setAuxSetup` is exposed as a plain `TcxSystem.set_aux_setup(name, *, app, et, ty, fr)` method with **no corresponding device entity** — consistent with the rest of this codebase, where no other `*Setup`-style action (e.g. `setFeatureCircuitSetup`) is modeled as an HA entity; configuration writes are administrative, not toggleable state. The field set (`app`/`et`/`ty`/`fr`) matches the one documented payload example available for this action.

### `AuxType` (`aux0.ty`)

Added to `enums.py` and the protocol reference's Enum Wire Values section. Not used for `TcxAuxLight`/`TcxAuxSwitch` dispatch — `et` (`LightType`) already disambiguates lights from non-lights and was already established in this codebase before this change. `ty` is only used cosmetically, for `TcxAuxSwitch.model` (e.g. `"Pump"`, `"Relay"`) when present. Unlike the rest of this reference doc, `AuxType`'s wire values were supplied via external protocol research rather than this repo's own decompiled-source/live-capture pipeline — flagged as not independently confirmed.

### Freeze-protection set point (`TcxFreezeSetPoint`)

Top-level `freezeSP` ("Freeze protection set point") is modeled as an `AqualinkNumber`, writable via the confirmed `setFreezeSetPoint` action (`NAMESPACE_TCX`). `freezeSP` isn't nested under any device object in `state.reported` — `set_freeze_set_point`'s delta mirrors that flat shape (`{"freezeSP": temp}`, not wrapped in a device key like `TspBdy0.waterTempSet`).

A sibling top-level field, `lowAirSP` ("Low air temperature threshold"), is unambiguously an *air*-temperature reading by name but has no documented write action — `setFreezeSetPoint` maps to `freezeSP` by the same 1:1 action-name-to-field-name convention this implementation already relies on elsewhere (`setWaterTempSetpoint` → `waterTempSet`, `setLvhAppType` → `lvh1.app`). `freezeSP`'s own live-captured example value (`33` raw → `3.3°C`) is close enough to freezing to support it being the real freeze-protection threshold, whatever sensor it's actually keyed off; `lowAirSP` is deliberately left unmodeled — user-scoped decision, not a confidence gap.

Same tenths-of-a-degree wire scaling as `waterTempSet`/`water.value`/`solar.value` (`_wire_temp_to_display`/`_display_temp_to_wire`), and the same whole-degree step convention as `TcxClimate.target_temperature` (the wire stores tenths; the public API only accepts whole degrees). Bounds (`_FREEZE_SP_MIN/MAX_F/_C` in `device.py`) are `34–42°F` (`1–6°C`), per a user-supplied device spec (`60–104°F`/`34–42°F`, `1°F` step, for water/solar/freeze-protection set points respectively) — see "Heater/solar min/max set-point" below for the shared water/solar bounds.

### Water and solar heater set points (`TcxWaterSetPoint`, `TcxSolarSetPoint`)

`TspBdy0.waterTempSet` and `TspBdy0.solarTempSet` are each modeled as a synthetic sibling of `TcxClimate` — same technique as `lvh1`/`lvh1_enable`, built from the same `TspBdy0` dict under synthetic keys (`TspBdy0_water`, `TspBdy0_solar`) rather than folded into the Climate entity itself (`AqualinkClimate` only has one `target_temperature`; a body with both water and solar heat sources needs two independent setpoints, and some consumers want the setpoint without a full Climate entity).

`TcxWaterSetPoint` duplicates `TcxClimate.target_temperature`/`set_temperature` as a standalone Number — it reuses the exact same, already-confirmed `set_water_temp_setpoint` write path `TcxClimate._set_temperature` already calls, no new action. `TcxSolarSetPoint` is writable via the confirmed `setSolarTempSetpoint` action, same field-name convention as `setWaterTempSetpoint` → `waterTempSet`. Both share `TcxClimate`'s bounds (`_TEMP_SETPOINT_MIN/MAX_F/_C`) and tenths-of-a-degree scaling.

### Heater/solar min/max set-point

`TspBdy0` does not include explicit set-point bounds in the observed shadow schema, for either `waterTempSet` or `solarTempSet`. The implementation uses hardcoded defaults — `60–104°F` (`16–40°C`), `1°F` step — per a user-supplied device spec, shared by `TcxClimate.min_temp`/`max_temp` and `TcxSolarSetPoint.min_value`/`max_value` (`_TEMP_SETPOINT_MIN/MAX_F/_C` in `device.py`). Celsius bounds are the Fahrenheit values converted and rounded to the nearest whole degree (`60°F=15.56°C→16`, `104°F=40.00°C→40`), not independently specified. If the shadow includes bounds in practice, this should be updated to read them from the data.

### VSP speed commands

`ecm0.cmdSpd` (commanded speed RPM) is the write target for `set_vsp_speed`/`TcxVariableSpeedPump.set_percentage`/`set_preset_mode`. The `spdList` entries expose named presets. The percentage API maps linearly between `ecm0.minSpd` and `ecm0.maxSpd`.

**Likely non-functional on real hardware.** Per user-supplied research into the reference app's own behavior: `cmdSpd` is displayed on the home tile (`"{cmdSpd} RPM"`) but is confirmed **device-reported only** — the app itself never writes it. Combined with delta #8 (no VSP action matches "set current commanded speed" either), there's now a second, independent signal that this write path doesn't correspond to any real app-driven control: not just "no matching action name," but "the app doesn't write this field at all." No alternative write target is documented anywhere in the protocol reference for "run at this speed now" — every other VSP-writable field (`minSpd`/`maxSpd`/`prmSpd`/`frzSpd`/`prmDur`/`spdList`) is a *configuration* parameter (bounds, named presets, timed events), not a live/immediate speed command. It's plausible the real pump only ever runs at whatever speed its own internal schedule/preset/priming/freeze-protect logic currently selects, with no "set arbitrary speed now" user command existing in the reference app at all.

The code is left as-is (best-available inference, no better alternative known) but this should not be treated as a working feature without live-hardware verification — see delta #8's updated caveat.

### Speed fields intentionally not modeled

`filt0.manSpd`/`ecm0.manSpd`/`ecm0.reqSpd`/`filt0.sp`/`ecm0.qcSpd`/`ecm0.qcDur` are **not modeled as devices at all** — no `TcxSpeedSensor`-style class remains in this codebase (it was removed as dead code once its last user, `qcSpd`, was dropped). Per user-supplied research into the reference app: `manSpd` (both `filt0` and `ecm0`), `reqSpd`, and `filt0.sp` are neither displayed nor written by the app (see the "Reference app display/write behavior" table in `docs/reference/systems/tcx.md`); `qcSpd`/`qcDur` have documented actions (`setQuickCleanSpeed`/`setQuickCleanDuration`) but quick-clean is confirmed unused by TCX firmware. `cmdSpd` is deliberately **not** duplicated as a standalone sensor either — already backs `percentage`/`preset_mode` (see "VSP speed commands" above).

### VSP speed/duration set points (`TcxVspMinSpeed`, `TcxVspMaxSpeed`, `TcxVspPrimingSpeed`, `TcxVspFreezeProtectSpeed`, `TcxVspPrimingDuration`)

`ecm0.minSpd`/`maxSpd`/`prmSpd`/`frzSpd`/`prmDur` each have a confirmed `vsp`-namespace write action (`setMinMasterSpeed`/`setMaxMasterSpeed`/`setPrimingSpeed`/`setFreezeProtectSpeed`/`setPrimingSpeedDuration`) and are modeled as `AqualinkNumber` devices, synthesized in `_update_devices()` under synthetic keys (`ecm0_minSpd` etc., `_ECM0_WRITABLE_SPEED_FIELDS` in `system.py`) — each candidate carries the *full* `ecm0` dict (not just the one field), so `TcxVspMinSpeed`/`TcxVspMaxSpeed` can read each other's current value for the `minSpd <= maxSpd` invariant, and `TcxVspPrimingSpeed`/`TcxVspFreezeProtectSpeed` can read the dynamic `[minSpd, maxSpd]` bounds — all per a user-supplied device spec (ranges/steps not in the reference doc's original field table, supplied via external protocol research like `AuxType` above).

Absolute bounds: `minSpd`/`maxSpd` are `600–3450` RPM per spec, except some hardware variants ("SVRS") report an effective minimum of `1050` RPM instead — not detectable from wire data (no variant/model flag confirmed for this), so `600` is used uniformly as the floor; `TcxVspMinSpeed.max_value`/`TcxVspMaxSpeed.min_value` still enforce the `minSpd <= maxSpd` invariant dynamically regardless. `prmDur` (priming duration) is `0–300` seconds, `60`s step, wire unit already seconds — no temperature-style `/10` scaling.

`ecm0.spdList` (named speed presets) is rewritable via the confirmed `setSpeedsList` action — exposed as `TcxSystem.set_vsp_speeds_list(entries)` with **no corresponding device entity**, same precedent as `set_aux_setup`: names/count are fixed per spec (only speed values are configurable), an administrative/config write rather than per-entity toggleable state.

No VSP action matches "set current commanded speed" (`cmdSpd`) — `set_vsp_speed` still falls back to the `tcx` namespace's generic `"setState"` action (delta #8), unaffected by this addition.

### Filter pump write target (`pool.st`)

`set_filter_pump`'s write target is `pool.st`, not `filt0.st` — confirmed via external protocol research. `filt0.st` carries read/status fields only for this action; `TcxFilterPump.is_on` is unchanged and still reads `filt0.st` (presumed to mirror the same on/off state — not independently confirmed, but no evidence contradicts it). This resolves the semantics of the `pool` object, previously deferred (see delta #11): it's not merely an unused valve-position indicator, it's the real write target for `setFilterPumpState`. `pool` itself is still not parsed into any device — the fix is scoped to the write path only.

### SWC device modelling

The SWC chlorinator is modelled as a boost on/off switch (`TcxChlorinatorBoost`) rather than a richer device. The output percentage (`outputPcnt`) and salinity are not yet surfaced as separate sensor devices.

## Deltas vs Protocol Reference

| # | Delta | Reason |
|---|---|---|
| 1 | SWC exposes boost only | Richer SWC surface (output %, salinity, mode) is future work |
| 2 | Heater/solar bounds hardcoded (`60–104°F`/`16–40°C`, shared by `TcxClimate`, `TcxWaterSetPoint`, and `TcxSolarSetPoint`) | Shadow bounds field presence not confirmed. Values are per a user-supplied device spec rather than a guess; Celsius bounds are still a rounded Fahrenheit conversion, not independently specified |
| 3 | ~~ZigBee write payload shape unverified~~ — **resolved** | `set_zigbee_state` now posts `{name: {"st": N}}` (i.e. `{"auxz0": {"st": N}}`), confirmed via protocol research against the `_zig` sub-shadow's write shape (`{"state":{"desired":{"auxz0":{"st":1}}}}`) — see protocol reference's "ZigBee" command reference |
| 4 | REST sub-shadow reads (`_filt`, `_ecm`, `_fea`, `_zig`, `_sched`, `_pib0`, `_scene`) removed entirely — no longer fetched | Confirmed non-functional against real hardware — direct live probe of all 7 sub-shadow URLs returns `401 Unauthorized`; previously the "REST requests for all subsystems" behavior that motivated this change. Feature-circuit/ZigBee discovery now runs against the unified reported tree assembled from the WS Authorization payload instead (see "Feature-circuit / ZigBee discovery" above); `filt0`/`ecm0` field enrichment from `_filt`/`_ecm` has no replacement |
| 5 | ~~WS Authorization-ack payload shape assumed to mirror REST's flat `state.reported` envelope~~ — **resolved**: confirmed namespace-keyed on real hardware (see "WebSocket-primary reads and writes" above); `StateStreamer`/`DataStreamer`/`EventStreamer` delta payload shape is still unconfirmed (no delta observed live yet) | Full-state shape confirmed via live wire capture; delta shape remains inferred — `_reported_from_payload()` defensively supports both a flat and a namespace-keyed payload so either resolves correctly once confirmed |
| 6a | ~~Feature-circuit key pattern (`feaCircuit[N]`) is unconfirmed against real hardware~~ — **resolved** | Live wire capture confirmed the real shape: feature circuits use key `fcr[N]` (not `feaCircuit[N]`). `_parse_fea_sub_shadow`/`TcxFeatureCircuit` dispatch updated to match — live-verified against real hardware (`list-devices` discovers the `fcr0` circuit as a switch) |
| 6b | ~~ZigBee device location (`zig` dict keyed by address) unconfirmed against real hardware~~ — **resolved** | Live wire capture confirmed the real shape: the ZigBee radio's own status lives at top-level `zig` (scalar fields, not a dict of devices) while attached ZigBee devices appear as separate top-level `auxz[N]` keys — analogous to `aux[N]`. `_parse_zig_sub_shadow`/`TcxZigbeeSwitch`/`set_zigbee_state` updated to match; see "Feature-circuit / ZigBee discovery" above |
| 7 | Per-action WS command payload shapes inferred by reusing each write method's existing REST desired-state delta (e.g. `{"filt0": {"st": state}}`) as the frame's `payload`, plus `clientToken` | The reference doc documents the command envelope but not field-level payloads per action; this is the only confirmed field-naming source available |
| 8 | `set_vsp_speed` uses the generic `tcx` namespace `"setState"` action, and its write path is likely non-functional | No documented VSP namespace action matches "set current commanded speed" (`cmdSpd`) — the other VSP actions are all specific-purpose (priming/min/max/quick-clean/freeze speeds). Independently confirmed via user-supplied research into the reference app: `cmdSpd` is displayed on the home tile but is **device-reported only** — the app itself never writes it. No known alternative write target exists for "run at this speed now"; see "VSP speed commands" above |
| 9 | ~~Air sensor synthesized from `airTemp`/`airSnsr` scalar fields (per reference doc field table)~~ — **resolved** | Live wire capture confirmed real hardware doesn't emit top-level `airTemp`/`airSnsr` at all — the air reading arrives as a full `pib0`-namespace `air: {value, us, fr, ...}` object (same shape as `water`/`solar`), separate from an unrelated `hubAir`/`airSnsr` pair at the main-namespace level (still unmodeled). `_update_devices`/`TcxAirSensor` updated to match, with the same tenths-of-a-degree scaling as `water`/`solar` — live-verified against real hardware (`list-devices` shows a populated `air` sensor value) |
| 10 | Temperature wire fields (`waterTempSet`, `water.value`, `solar.value`, `freezeSP`, `lowAirSP`) assumed to be whole degrees in the active unit | Live wire capture shows they're tenths of a degree instead — confirmed by `freezeSP=33`/`lowAirSP=128` only making sense as `3.3`/`12.8`, and `waterTempSet`/`water.value` agreeing at raw `283` only making sense as `28.3°C`. Fixed for water/solar sensors and climate current/target temperature (read and write). `freezeSP` is now surfaced as `TcxFreezeSetPoint` (see deltas #18/#19) and receives the same tenths-of-a-degree scaling on read/write; `lowAirSP` remains unmodeled and needed no change |
| 11 | ~~`pool` object not parsed into any device~~ — **partially resolved**: `pool.st` confirmed as `set_filter_pump`'s real write target (was `filt0.st`) | `pool` itself (`et: "V_POS"`, `app: "POOL_M"`) is still not parsed into a device — only the write-path fix is in scope; full semantics/modeling remains deferred |
| 12 | `jva1`/`jva2` write path (`NAMESPACE_PIB`/`"setJvaState"`) is inferred, never wire-confirmed | No "PIB" command entries exist in the reference doc despite "PIB" being a listed namespace. Same inference precedent as `set_vsp_speed` (delta #8). Not exercised against real hardware — covered by mocked tests only |
| 13 | `pib0`'s own board-identity metadata (`sn`/`vr`/`pibConfig`/`app`) intentionally not modeled as a device | Consistent with the earlier decision not to model the `zig` namespace's own radio-metadata block as a device — only individually attached sub-devices become entities |
| 14 | `spare` (live-observed alongside `jva1`/`water`/`solar`/`air`/`aux0` in the `pib0` namespace) intentionally left entirely unparsed | Not confirmed to be in active use on any observed hardware (live value is a `-1311` sentinel with an undocumented `us=0` status); the reference doc has only a one-line stub for it, no confirmed sub-object schema |
| 15 | `set_lvh_app_type`/`set_aux_setup`/`set_aux_freeze_protect` payload shapes inferred by reusing the same "wire field name -> desired-state delta" convention as delta #7 | Action names (`setLvhAppType`/`setAuxSetup`/`setIsAux0FreezeProtect`) and their namespace (`tcx`/`NAMESPACE_TCX`) are confirmed from the Command Reference table; no field-level payload example exists for any of the three. `set_aux_freeze_protect(enabled)` takes no aux-name parameter — target is hardcoded to `aux0`, matching the action name itself (see "Aux freeze protect" above). ~~`set_aux_light`/`reset_aux_light` payload shapes and namespace~~ — **resolved**, see delta #16 |
| 16 | ~~`TcxAuxLight` exposes raw `currClr`/`cmdClr` color-index control only, no named `effect`/`effect_list`; `set_aux_light`/`reset_aux_light` assumed `NAMESPACE_TCX` with an empty `reset_aux_light` payload~~ — **resolved** | External protocol research confirmed: (1) both actions use `NAMESPACE_PIB` (`"pib"`), not `NAMESPACE_TCX`; (2) `reset_aux_light`'s delta carries `{"rstClr": index}` (the current color's index), not an empty object; (3) a fixed, ordered, TCX-specific color-name list exists per color-capable `LightType` (`JL`/`PSS`/`IB`/`HU`), 1-based against `cmdClr`/`currClr`/`rstClr` — now backing `TcxAuxLight.effect`/`effect_list` via `_TCX_LIGHT_COLORS` (see "Aux light control" above) |
| 17 | `AuxType` (`aux0.ty`) enum values supplied via external protocol research, not this repo's own decompiled-source/live-capture pipeline | Source doesn't match the confidence level of the rest of this reference doc; not used for dispatch (see "`AuxType`" above), cosmetic use only |
| 18 | `set_freeze_set_point`'s flat `{"freezeSP": temp}` payload shape inferred by the same convention as delta #7/#15 | Action name (`setFreezeSetPoint`) and namespace (`tcx`) are confirmed; no field-level payload example exists. Unlike every other write in this file, `freezeSP` isn't nested under a device key on read, so the delta isn't either |
| 19 | `freezeSP` assumed to be the freeze-protection threshold that `setFreezeSetPoint` writes, rather than the sibling `lowAirSP` field | User-scoped decision (see "Freeze-protection set point" above) — `setFreezeSetPoint`'s name matches `freezeSP` by this codebase's established action-name-to-field-name convention; `lowAirSP` has no documented write action at all and is left unmodeled |
| 20 | `TcxFreezeSetPoint` min/max bounds (`_FREEZE_SP_MIN/MAX_F/_C`, `34–42°F`/`1–6°C`) hardcoded | Shadow bounds field presence not confirmed — same caveat as delta #2 (heater/solar bounds), also per the same user-supplied device spec |
| 21 | `set_solar_temp_setpoint`'s `{"TspBdy0": {"solarTempSet": temp}}` payload shape inferred by the same convention as `set_water_temp_setpoint` | Action name (`setSolarTempSetpoint`) and namespace (`tcx`) are confirmed from the Command Reference table; no field-level payload example exists, same caveat as delta #7 |
| 22 | VSP speed/duration ranges/steps (`600–3450` RPM min/max, `25` RPM step, `0–300`s/`60`s priming duration) and the `pool.st` filter-pump write-target correction supplied via external protocol research, not this repo's own decompiled-source/live-capture pipeline | Same confidence caveat as `AuxType` (delta #17) — not independently confirmed by this repo's own pipeline |
| 23 | `TcxVspMinSpeed`/`MaxSpeed` absolute floor hardcoded to `600` RPM uniformly | Some hardware variants ("SVRS") reportedly use an effective `1050` RPM floor instead; no variant/model flag confirmed in the wire data to distinguish them, so this can't be read dynamically |
| 24 | `set_vsp_speeds_list`'s `{"ecm0": {"spdList": entries}}` payload shape inferred by the same convention as delta #7 | Action name (`setSpeedsList`) and namespace (`vsp`) are confirmed; no field-level payload example exists. No device entity — same precedent as `set_aux_setup` (delta-free administrative write) |
| 25 | `ecm0.qcSpd`/`qcDur` (`setQuickCleanSpeed`/`setQuickCleanDuration`) not wired up despite documented actions | Confirmed unused by TCX firmware per the same user-supplied spec as delta #22 — neither is surfaced as a device |
| 26 | `filt0.manSpd`/`ecm0.manSpd`/`ecm0.reqSpd`/`filt0.sp` intentionally not modeled as devices at all — `TcxSpeedSensor` removed entirely (dead code once `qcSpd`, its last user, was also dropped) | Confirmed via user-supplied research into the reference app that none of these fields are displayed or written by the app — see "Reference app display/write behavior" in the protocol reference |
| 27 | `set_vsp_speed`'s `cmdSpd` write path elevated to "likely non-functional," not just "no matching action name" | Confirmed via the same research: `cmdSpd` is displayed on the app's home tile but is device-reported only, never written by the app. No known alternative write target exists for "run at this speed now" — see "VSP speed commands" above |
