"""Schritt 2: prüft, ob das Backend-Grundgerüst vollständig ist.

Aufruf (im Ordner backend, venv aktiv):  py -m pytest -v
"""
import importlib
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent

# Unterordner aus dem Guide, jeder braucht eine __init__.py
PACKAGES = ["app", "app.ingest", "app.models", "app.wildlife",
            "app.routing", "app.report", "app.validation"]

# Pakete aus requirements.txt -> Name beim Import
LIBS = ["fastapi", "uvicorn", "httpx", "shapely", "sklearn",
        "pytest", "dotenv", "google.genai"]

ENV_KEYS = ["FIRMS_MAP_KEY", "GEMINI_API_KEY", "GEMINI_MODEL"]


@pytest.mark.parametrize("pkg", PACKAGES)
def test_package_importable(pkg):
    # Ordner existiert, hat __init__.py und lässt sich importieren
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
    for name in ["fastapi", "uvicorn[standard]", "httpx", "shapely", "scikit-learn",
                 "pytest", "python-dotenv", "google-genai"]:
        assert name in text, f"{name} fehlt in requirements.txt"


def test_env_example_has_only_placeholders():
    # Vorlage enthält alle Schlüssel, aber keine echten Werte
    lines = (BACKEND / ".env.example").read_text(encoding="utf-8").splitlines()
    values = dict(l.split("=", 1) for l in lines if "=" in l and not l.startswith("#"))
    for key in ENV_KEYS:
        assert key in values, f"{key} fehlt in .env.example"
    assert values["FIRMS_MAP_KEY"] == "dein_key"
    assert values["GEMINI_API_KEY"] == "dein_key"


def test_env_is_gitignored():
    rules = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".env" in rules
    assert "!.env.example" in rules
