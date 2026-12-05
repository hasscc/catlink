# Fresh 2 validation checklist

Target hardware: CL-FD-01 / Standard_Edition / FEEDER_PRO, V01.39. Automated tests use synthetic examples derived from sanitized response shapes; they do not prove physical actuation.

Reported working in supervised beta.2 use: email login, discovery, bowl weight with manually verified source-unit selection, primary feeding controls, settings, schedule and night-mode operations. This is a device-owner report, not independent certification. New indicator and notification writes still require hardware validation. For the indicator verify the raw on code, physical state and persistence. For notifications check disabled flags, readback and delivery. Keep calibration and maintenance opt-in, verify physical prerequisites before running, and do not replay uncertain writes. Verify all remaining daily intake units, rollover, history and pet attribution before offering aggregated metrics. No quantitative reservoir mass or battery percentage is asserted.

Regression requirements: legacy device types, phone authentication, entity IDs, missing/null states, application errors, source-unit selection, read-back mismatch and disabled notification permissions. Keep native feeding schedules intact. Preserve original authorship for PRs #74–#77. Upstream maintainers can split or reorder the overlapping changes as appropriate.
