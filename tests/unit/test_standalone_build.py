"""The committed single-file demo must be exactly what tools/build_standalone.py produces from web/ and the agents."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _builder():
    spec = importlib.util.spec_from_file_location("build_standalone", ROOT / "tools" / "build_standalone.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_standalone_page_is_up_to_date():
    builder = _builder()
    assert builder.OUTPUT.read_text(encoding="utf-8") == builder.build(), (
        "dist/ReliefNet-Standalone.html is stale: run `python tools/build_standalone.py`."
    )


def test_standalone_page_is_self_contained_and_locked_down():
    page = _builder().build()
    assert 'src="/assets/' not in page and 'href="/assets/' not in page
    assert "default-src 'none'" in page
    assert "const ReliefLocal" in page  # the seven agents run in the page itself
