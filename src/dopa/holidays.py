"""Public holidays for the calendar, from the `holidays` package (lunar dates, substitute days).
Best effort: an unknown country or a missing package gives no holidays, never an error."""
import datetime as dt
from functools import lru_cache

_LANG = {"ko": "ko", "en": "en_US"}  # UI language -> the package's locale name


def supported() -> set[str]:
    try:
        import holidays  # noqa: PLC0415
    except ImportError:
        return set()
    return set(holidays.list_supported_countries())


@lru_cache(maxsize=64)
def _year(country: str, year: int, lang: str | None) -> tuple:
    try:
        import holidays  # noqa: PLC0415
        cls = holidays.country_holidays(country, years=year)
        loc = _LANG.get(lang or "")
        h = holidays.country_holidays(country, years=year,
                                      language=loc if loc in cls.supported_languages else None)
        return tuple((d.isoformat(), n) for d, n in sorted(h.items()))
    except Exception:  # noqa: BLE001 - ImportError, unknown country (NotImplementedError), bad data
        return ()


def between(country: str | None, start: dt.date, end: dt.date, lang: str | None = None) -> dict[str, str]:
    """{iso date: name} for start..end inclusive; {} without a country."""
    if not country:
        return {}
    c, a, b = country.upper(), start.isoformat(), end.isoformat()
    return {d: n for y in range(start.year, end.year + 1) for d, n in _year(c, y, lang) if a <= d <= b}
