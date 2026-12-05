# Fresh 2 Standard release acceptance criteria

Target: CL-FD-01 / Standard_Edition, FEEDER_PRO, firmware V01.39. Do not treat synthetic tests as hardware validation.

## Required functionality

- Correct mass units: verify raw bowl value against simultaneous app gram reading and account unit preference; native numeric gram sensors, metric/imperial display; explicitly labelled history amounts; cat weight kg, timestamps correct in HA.
- Feeding: smart/scheduled mode, weight-per-serving calibration, smart refill portions, maximum daily servings, scheduled-mode bowl limit, native schedule list and enable/disable, manual dispensing with verified portion limits. Read back changes; preserve other parameters and schedules, never replay commands.
- Monitoring: bowl weight/status, categorical reservoir status, total eaten today, latest meal mass/time/duration, daily records, battery sufficient/low and power status, desiccant days and last replacement date, connected status, genuine errors vs unavailable.
- Settings: indicator light, night mode and times, child lock; verified desiccant reset and scale tare only as deliberate actions; device notification events for meal, low food, bowl misplaced, no dispense, motor stall, firmware update; timezone and pet association only where verified.
- Permissions: test shared-account read and allowed writes; surface denied commands, no fabricated success. No destructive unbind, factory reset, delete history or forced firmware update controls.
- Preserve all existing unique IDs and entity registry assignments, working email and legacy phone auth, remove wrong-domain warnings and unnecessary raw personal data logging. Keep prior version installable.
- Tests: current HA/Python compatibility, old devices, both unit systems, missing fields, explicit error responses, failure and timeout, no replay, readback mismatch, polling, restart and reload. Test actual CL-FD-01 and compare app readings before publishing.

## Evidence still required

The app confirms functionality, not cloud request/response field shapes or write permissions. Read the actual device detail, account unit preference, consumables, schedule and feeding-history responses with redacted, allowlisted diagnostics. Compare simultaneous measurements. Resolve account vs device time zone. A raw weight of 0.56 and later app value of 16 g are consistent with ounces but are not simultaneous. Do not silently multiply unlabelled readings. Do not infer battery percentage or reservoir mass from categorical states.

Reference: https://github.com/myluzh/catlink-client-py/blob/main/docs/api.md and upstream PR #77. Inspect documented endpoint methods, enum values, units and response structures; no guessing.

## Current implementation boundary

The authenticated audits established response fields for Fresh 2 Standard V01.39. The account-level source-unit option normalizes a confirmed gram/ounce reading; the default is unverified rather than silently mislabeling a measurement. An app reading of 17 g and rounded HA reading of 1 g, plus an earlier raw value of 0.56, support the ounce interpretation on the audited installation, but do not establish the units of every account or device. Select ounces for that installation. Do not rewrite prior statistics automatically.

Extended read-only monitoring and unit corrections passed regression validation on the development branch. The app command contracts, mode enums, permissions, historical-row schema, and remaining firmware-specific behaviors are not verified. Do not advertise complete device control or enable speculative writes. The main branch may contain development code without a published stable release.

## Experimental controls checkpoint

The supplementary app-contract investigation supplied request forms for manual dispensing, feeding mode, smart settings, scheduled limit, child lock, schedule operations, night mode and maintenance. These are implemented behind an explicit opt-in limited to Standard_Edition, with readback where applicable and no automatic write replay. The code revision passed 324 automated tests. Live validation is still required; software rollback does not revert physical actions or cloud settings. Indicator and notification setters remain unknown. Do not call the release complete or submit unverified hardware claims upstream.

## v2.2.0 release scope

The owner reported main feeding controls working on beta.2; this is a user report, not automated hardware certification. The targeted API analysis recovered indicator and notification contracts and a live read-only notification response. Implementation uses explicit request codes, conservative read-back, dynamic permission-aware notifications, no command replay, and raw intake telemetry without a daily mass claim. New writes and complete calibration are still experimental, enabled only by opt-in. Do not claim individual consumption or a verified daily total. See fresh2-controls.md for limitations.
