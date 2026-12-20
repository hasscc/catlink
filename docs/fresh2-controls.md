# Fresh 2 Standard controls

The main feeding controls were reported working by the device owner on firmware V01.39 with v2.2.0-beta.2. New indicator and notification writes have not yet been tested on hardware. Enable the existing experimental controls option to expose writable entities; it defaults off. No action runs on setup.

- Manual dispensing: 1–5 servings per explicit command. Cloud acknowledgement alone does not confirm physical dispensing. Do not retry an ambiguous result.
- Feeding mode, smart refill/daily maximum/threshold, scheduled pause limit, child lock and global schedule enable: current settings are read before writes and read-back is required.
- Actions: `catlink.fresh2_schedule` (daily add, edit preserving recurrence, delete, toggle), `catlink.fresh2_night_mode` (explicit interval), `catlink.fresh2_maintenance` (confirmed scale zero / serving calibration). Times are device-local. Individual weekday mapping is not inferred. Maintenance starts a command; calibration may dispense food. Never initiate maintenance or feeding on setup.
- Indicator: select On or Off. Request codes are `00` and `02`; observed off response is CLOSE. The exact on response code remains unverified. A changed non-CLOSE/non-AUTO_INDUCTION code following a successful on command is retained for the session, not hardcoded across devices. A missing or unverified response is unknown. Check the physical LED and app before relying on its state.
- Notification preferences: the live list is refreshed periodically and before any change. Every returned valid item has a read-only status sensor; switches exist only for items explicitly writable by the server. An unavailable or disabled item cannot be modified. A successful write requires matching read-back. Notification delivery itself is not validated.
- Intake: the raw totalFoodIntake field and recent event type are available without a fabricated unit or daily aggregation. A FOOD_OUT event records dispensing, not eating; no per-pet totals are inferred.

The independent client and user-supplied static API contract analysis supplied request shapes. The analyzed app was obtained from a third-party mirror with official build equivalence unverified. No decompiled code is copied. UI bounds are conservative input checks, not guarantees of server acceptance. Writes are never automatically replayed. Keep native schedules and supervise commands until verified. Software rollback does not undo physical actions or settings.

Remaining limitations: full calibration result workflow, verified daily intake and duration, historical timeline, actual indicator on enum, notification write/delivery validation and cross-model/cross-region compatibility.

## Native indicator light

The opt-in indicator is also available as an HA light with on/off only. The existing select remains for compatibility; both use the same validated request path and device read-back. No brightness or color control is asserted. Unknown on codes remain unknown until observed; no automatic device changes occur at setup.
