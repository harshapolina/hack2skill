"""Build dist/ReliefNet-Standalone.html: the real dashboard plus in-browser agents, in one file.

The standalone page needs no server. It opens straight into the dashboard (no sign-in), uses live Open-Meteo weather,
OSRM roads and Nominatim addresses, and Gemini when the user pastes a key. Run: python tools/build_standalone.py
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
PARTS = Path(__file__).with_name("standalone")
OUTPUT = ROOT / "dist" / "ReliefNet-Standalone.html"
# In-browser stand-ins for the FastAPI server, in load order: data, public services, agents, mission actions, API router.
LOCAL_PARTS = ("local_data.js", "local_services.js", "local_planner.js", "local_actions.js", "local_server.js")

CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; "
    "form-action 'none'; connect-src https://api.open-meteo.com https://geocoding-api.open-meteo.com "
    "https://routing.openstreetmap.de https://nominatim.openstreetmap.org https://generativelanguage.googleapis.com"
)
LOCAL_API = """async function api(path, body) {
  try { return await ReliefLocal.request(path, body); }
  catch (error) {
    if (error.status === 401 && user && !path.startsWith('/api/auth/')) sessionEnded();
    throw error;
  }
}
"""


SCRIPT_TAG = re.compile(r'  <script defer src="/assets/(js/[a-z]+\.js)"></script>\n')


def replace_once(text: str, old: str, new: str) -> str:
    """Replace exactly one occurrence, failing loudly if the source changed."""
    if text.count(old) != 1:
        raise SystemExit(f"Expected one occurrence of: {old[:70]!r}")
    return text.replace(old, new)


def dashboard_script(html: str) -> str:
    """Join the dashboard scripts in the order index.html loads them."""
    parts = SCRIPT_TAG.findall(html)
    if not parts:
        raise SystemExit("No dashboard scripts found in web/index.html")
    return "\n".join((WEB / part).read_text(encoding="utf-8") for part in parts)


def build() -> str:
    """Inline the dashboard's CSS and JavaScript plus the in-browser agents into one HTML page."""
    html = (WEB / "index.html").read_text(encoding="utf-8")
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    app = dashboard_script(html)
    agents = "\n".join((PARTS / name).read_text(encoding="utf-8") for name in LOCAL_PARTS)

    app, count = re.subn(
        r"async function api\(path, body\) \{.*?\n\}\n", lambda _: LOCAL_API, app, count=1, flags=re.DOTALL
    )
    if count != 1:
        raise SystemExit("Could not find api() in web/js/core.js")
    local = "const ReliefLocal = (() => {\n" + agents + "\nreturn { request, geminiKey };\n})();\n"

    html = replace_once(
        html,
        '<meta charset="utf-8">',
        f'<meta charset="utf-8">\n  <meta http-equiv="Content-Security-Policy" content="{CSP}">',
    )
    html = replace_once(html, '<link rel="stylesheet" href="/assets/styles.css">', "<style>\n" + css + "\n</style>")
    html = SCRIPT_TAG.sub("", html)
    script = local + "\n" + app.replace("</script", "<\\/script")
    return replace_once(html, "</body>", "<script>\n" + script + "</script>\n</body>")


def main() -> None:
    """Write dist/ReliefNet-Standalone.html, and copy it to the path given as the first argument."""
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(build(), encoding="utf-8")
    print(f"Wrote {OUTPUT} ({OUTPUT.stat().st_size // 1024} KB)")
    if len(sys.argv) > 1:
        target = Path(sys.argv[1])
        target.write_text(OUTPUT.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"Copied to {target}")


if __name__ == "__main__":
    main()
