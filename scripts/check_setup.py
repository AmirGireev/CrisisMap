"""Schritt 1: prüft, ob die nötigen Programme installiert sind.

Aufruf (im Projektordner):  python scripts/check_setup.py
"""
import re
import shutil
import subprocess
import sys

# Mindestversionen laut Guide
MIN_PYTHON = (3, 11)
MIN_NODE = (20, 0)


def parse_version(text):
    """Holt (Haupt, Neben) aus Text wie 'v22.1.0'."""
    m = re.search(r"(\d+)\.(\d+)", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def run_version(cmd):
    """Gibt die Versionsausgabe zurück oder None."""
    exe = shutil.which(cmd)
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return (out.stdout or out.stderr).strip() or None


def check(name, found, minimum=None):
    """Ergebnis: (name, ok, meldung)."""
    if found is None:
        return name, False, "nicht gefunden - bitte installieren"
    if minimum:
        v = parse_version(found)
        if v is None or v < minimum:
            need = ".".join(map(str, minimum))
            return name, False, f"{found} ist zu alt - mindestens {need} nötig"
    return name, True, found


def collect():
    py = ".".join(map(str, sys.version_info[:3]))
    return [
        check("Python", py, MIN_PYTHON),
        check("Node.js", run_version("node"), MIN_NODE),
        check("npm", run_version("npm")),
        check("Git", run_version("git")),
    ]


def main():
    results = collect()
    for name, ok, msg in results:
        print(f"[{'OK' if ok else 'FEHLT'}] {name}: {msg}")
    if shutil.which("code") is None:
        print("[Hinweis] VS Code nicht gefunden (optional)")
    all_ok = all(ok for _, ok, _ in results)
    print()
    print("Alles bereit." if all_ok else "Bitte die markierten Programme installieren.")
    print("Nicht prüfbar: FIRMS-Key und Gemini-Key - die legst du selbst an.")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
