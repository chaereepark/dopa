"""PyInstaller entry point (AppImage / Windows exe). dopa-app.exe is the windowed build: no console."""
import os
import sys

if sys.stdout is None:  # windowed build: print() would fail
    sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115

from dopa.cli import main  # noqa: E402

sys.exit(main())
