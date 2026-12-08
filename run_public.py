"""Start the keyless live workspace with locally generated secrets and a first admin account."""

from os import environ
from pathlib import Path
from secrets import token_urlsafe

from core.limits import MIN_SECRET_LENGTH, MIN_SESSION_SECRET_LENGTH

ADMIN_EMAIL = "admin@reliefnet.local"


def ensure_secrets(settings: Path) -> dict[str, str]:
    """Create any missing private values in .env.public and return them all."""
    from dotenv import dotenv_values

    values = {key: value for key, value in dotenv_values(settings).items() if value} if settings.exists() else {}
    missing = {
        "OPERATOR_KEY": token_urlsafe(32),
        "SESSION_SECRET": token_urlsafe(48),
        "ADMIN_EMAIL": ADMIN_EMAIL,
        "ADMIN_PASSWORD": "Rn-" + token_urlsafe(12) + "-9",
    }
    additions = {key: value for key, value in missing.items() if key not in values}
    if additions:
        with settings.open("a", encoding="utf-8") as handle:
            handle.writelines(f"{key}={value}\n" for key, value in additions.items())
    return {**values, **additions}


def main() -> None:
    """Create any missing secrets, then serve keyless live mode on localhost with sign-in on."""
    import uvicorn

    values = ensure_secrets(Path(__file__).with_name(".env.public"))
    if len(values["OPERATOR_KEY"]) < MIN_SECRET_LENGTH or len(values["SESSION_SECRET"]) < MIN_SESSION_SECRET_LENGTH:
        raise SystemExit("OPERATOR_KEY and SESSION_SECRET in .env.public must be long private values.")
    environ.setdefault("REQUIRE_SIGN_IN", "true")  # real field records and driver links need accounts
    environ.update(
        USE_MOCKS="false",
        LIVE_PROVIDER="public",
        OPERATOR_KEY=values["OPERATOR_KEY"],
        SESSION_SECRET=values["SESSION_SECRET"],
        ADMIN_EMAIL=values["ADMIN_EMAIL"],
        ADMIN_PASSWORD=values["ADMIN_PASSWORD"],
    )
    print(
        f"Open http://127.0.0.1:8090 and sign in as {values['ADMIN_EMAIL']}. "
        "The password is ADMIN_PASSWORD in .env.public (keep that file private).",
        flush=True,
    )
    uvicorn.run("api.main:app", host="127.0.0.1", port=8090, access_log=False)


if __name__ == "__main__":
    main()
