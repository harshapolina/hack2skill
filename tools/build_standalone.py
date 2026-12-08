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

CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; "
       "form-action 'none'; connect-src https://api.open-meteo.com https://geocoding-api.open-meteo.com "
       "https://routing.openstreetmap.de https://nominatim.openstreetmap.org https://generativelanguage.googleapis.com")
LOCAL_API = """async function api(path, body) {
  try { return await ReliefLocal.request(path, body); }
  catch (error) {
    if (error.status === 401 && user && !path.startsWith('/api/auth/')) sessionEnded();
    throw error;
  }
}
"""
GEMINI_BUTTON = '<button id="gemini-key" class="btn small ghost gemini-btn" type="button">Connect Gemini</button>'
EXTRA_CSS = (".gemini-btn{margin-top:.6rem;color:#fff;border-color:#2c4a66;width:100%}"
             ".gemini-btn:hover:not(:disabled){background:#173450!important}.standalone-note{margin-top:.8rem}")


def replace_once(text: str, old: str, new: str) -> str:
    """Replace exactly one occurrence, failing loudly if the source changed."""
    if text.count(old) != 1:
        raise SystemExit(f"Expected one occurrence of: {old[:70]!r}")
    return text.replace(old, new)


def build() -> str:
    html = (WEB / "index.html").read_text(encoding="utf-8")
    css = (WEB / "styles.css").read_text(encoding="utf-8") + EXTRA_CSS
    app = (WEB / "app.js").read_text(encoding="utf-8")
    planner = (PARTS / "local_planner.js").read_text(encoding="utf-8")
    server = (PARTS / "local_server.js").read_text(encoding="utf-8")

    app, count = re.subn(r"async function api\(path, body\) \{.*?\n\}\n", lambda _: LOCAL_API, app, count=1, flags=re.S)
    if count != 1:
        raise SystemExit("Could not find api() in web/app.js")
    app = replace_once(app, "'Rule-based agents (set GOOGLE_API_KEY for Gemini)'", "'Rule-based agents'")
    local = ("const ReliefLocal = (() => {\n" + planner + "\n" + server
             + "\nreturn { request, connectGemini, geminiKey };\n})();\n")
    wiring = ("document.getElementById('gemini-key').addEventListener('click', ReliefLocal.connectGemini);\n"
              "if (ReliefLocal.geminiKey()) document.getElementById('gemini-key').textContent = 'Disconnect Gemini';\n")

    html = replace_once(html, '<meta charset="utf-8">',
                        f'<meta charset="utf-8">\n  <meta http-equiv="Content-Security-Policy" content="{CSP}">')
    html = replace_once(html, '<link rel="stylesheet" href="/assets/styles.css">', "<style>\n" + css + "\n</style>")
    html = replace_once(html, '<script type="module" src="/assets/app.js"></script>\n', "")
    html = replace_once(html, '<p id="engine" class="engine">Checking…</p>',
                        '<p id="engine" class="engine">Checking…</p>\n        ' + GEMINI_BUTTON)
    script = local + "\n" + app.replace("</script", "<\\/script") + "\n" + wiring
    return replace_once(html, "</body>", "<script>\n" + script + "</script>\n</body>")


def main() -> None:
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(build(), encoding="utf-8")
    print(f"Wrote {OUTPUT} ({OUTPUT.stat().st_size // 1024} KB)")
    if len(sys.argv) > 1:
        target = Path(sys.argv[1])
        target.write_text(OUTPUT.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"Copied to {target}")


if __name__ == "__main__":
    main()
