# Fresh 2 Standard experimental controls

Available in v2.2.0-beta.2, an experimental pre-release. Enable the experimental Fresh 2 controls option to expose controls; default off. No action runs on setup. Other FEEDER_PRO model variants remain read-only.

Supported implementation: manual dispensing 1–5 servings; feeding mode; smart refill/daily maximum/threshold; scheduled pause limit; child lock; global schedule toggle; desiccant reset. Device-targeted actions: fresh2_schedule (daily add, edit preserving recurrence, delete, toggle); fresh2_night_mode (explicit interval); fresh2_maintenance (confirmed scale zero / serving calibration). Times are device-local. Individual weekday mapping is not inferred. Maintenance starts a command; calibration may dispense food. Do not run these commands automatically on setup.

All contracts derive from the independent client and a user-supplied static API analysis report, not a live write validation. The analyzed app was obtained from a third-party mirror with independent official binary equivalence unverified. No decompiled code is copied. UI bounds are conservative input checks, not guarantees of server acceptance. Settings use read-back; cloud acknowledgement alone is not physical confirmation. A timeout never triggers a repeat write.

Still unresolved: indicator setter, notification config API, serving calibration result workflow, complete daily consumption/history semantics, full enum sets, account permission and hardware testing. Avoid claiming individual pet intake or hopper mass. Preserve manually verified bowl source units. Do not publish as stable until hardware validation; use previous released tag for rollback.
