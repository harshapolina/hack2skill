import os

# Keep the suite deterministic: demo providers use simulated weather and straight-line roads,
# Gemini is never called, and accounts live in memory.
os.environ.setdefault("RELIEFNET_OFFLINE", "1")
os.environ.setdefault("RELIEFNET_ACCOUNTS_DB", ":memory:")
# Most tests exercise roles, so they run with sign-in on; test_open_access covers the default.
os.environ.setdefault("REQUIRE_SIGN_IN", "true")
