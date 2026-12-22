from pathlib import Path

from deploy.endpoints import CHECKOUTS, preview


def test_stop_recognizes_local_previews_only():
    for root in CHECKOUTS:
        assert preview([".venv/bin/ci", "app", "--port", "8873"], root)
        assert preview(["python3.14", "-m", "marimo", "run"], root / "notebooks")
        assert not preview(["ci", "app"], Path("/tmp/another-project"))
        assert not preview(["python", "-m", "pytest", "ci", "app"], root)
        assert not preview(["ci", "check"], root)
        assert preview(["ci", "dev", "weather", "--preview"], root)
        assert preview(["constellation-insights", "--port", "8765"], root)
        assert not preview(["constellation-insights", "publish"], root)
        assert not preview(["constellation-insights", "pipeline", "run"], root)
