"""Dopa: one place for the work that is waiting on you."""
try:
    from ._build import BUILD  # written by CI: date + commit
except ImportError:
    BUILD = "local"
__version__ = f"dev ({BUILD})"
