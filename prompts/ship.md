# Step: ship

The code is done, reviewed and green. Prepare the release:

1. Write `README.md`: what it is (one paragraph), install (`install_cmd`), usage
   with real copy-pasteable examples (`run_cmd`; run them yourself to check the
   output you document is real), how to run tests, project layout, and a
   "Limitations" section taken from `docs/decisions.md` out-of-scope list and any
   blocked issues in `issues/`.
2. Write `CHANGELOG.md` with a `0.1.0` entry listing the delivered features.
3. If the app is meant to be launched, make sure there is an obvious entry point
   (e.g. a `bin/` script or `npm start`) that works from a fresh clone.

Do not change application behavior. Keep tests green. Return a short summary.
