# Prüft, ob das Backend-Grundgerüst vollständig ist.
import importlib
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent

PACKAGES = ["app", "app.ingest", "app.models", "app.protected",
            "app.routing", "app.report", "app.validation"]

LIBS = ["fastapi", "uvicorn", "httpx", "shapely", "numpy", "scipy",
        "pytest", "dotenv", "google.genai"]

ENV_KEYS = ["FIRMS_MAP_KEY", "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_FALLBACK_MODEL"]


@pytest.mark.parametrize("pkg", PACKAGES)
def test_package_importable(pkg):
    path = BACKEND.joinpath(*pkg.split("."), "__init__.py")
    assert path.is_file(), f"fehlt: {path}"
    importlib.import_module(pkg)


@pytest.mark.parametrize("lib", LIBS)
def test_library_installed(lib):
    importlib.import_module(lib)


def test_data_folders():
    assert (BACKEND / "data").is_dir()
    assert (BACKEND / "data" / "validation").is_dir()


def test_requirements_complete():
    text = (BACKEND / "requirements.txt").read_text(encoding="utf-8").lower()
    for name in ["fastapi", "uvicorn", "httpx", "shapely", "numpy", "scipy", "python-dotenv", "google-genai"]:
        assert name in text, f"{name} fehlt in requirements.txt"
    for heavy in ["scikit-learn", "geopandas", "osmium", "pytest"]:
        assert heavy not in text, f"{heavy} gehört nicht auf den Server (requirements-dev.txt)"
    dev = (BACKEND / "requirements-dev.txt").read_text(encoding="utf-8").lower()
    for name in ["-r requirements.txt", "pytest", "geopandas", "osmium"]:
        assert name in dev, f"{name} fehlt in requirements-dev.txt"


def test_env_example_has_only_placeholders():
    example = BACKEND / ".env.example"
    if not example.exists():
        pytest.skip(".env.example wurde entfernt")
    lines = example.read_text(encoding="utf-8").splitlines()
    values = dict(l.split("=", 1) for l in lines if "=" in l and not l.startswith("#"))
    for key in ENV_KEYS:
        assert key in values, f"{key} fehlt in .env.example"
    assert values["FIRMS_MAP_KEY"] == "dein_key"
    assert values["GEMINI_API_KEY"] == "dein_key"


def test_env_is_gitignored():
    rules = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".env" in rules
    assert "!.env.example" in rules
