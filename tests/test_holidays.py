import datetime as dt
import json

import pytest

from conftest import NOW
from dopa import app, config, holidays, util

Y26 = (dt.date(2026, 1, 1), dt.date(2026, 12, 31))


def write_cfg(d: dict):
    config.config_path().write_text(json.dumps(d), encoding="utf-8")


def test_kr_2026_lunar_and_substitute_days():
    h = holidays.between("KR", *Y26, "ko")
    assert h["2026-02-17"] == "설날" and {"2026-02-16", "2026-02-18"} <= h.keys()
    assert h["2026-09-25"] == "추석" and {"2026-09-24", "2026-09-26"} <= h.keys()
    assert "대체" in h["2026-10-05"]                       # 개천절 falls on a Saturday
    en = holidays.between("kr", *Y26, "en")
    assert en["2026-09-25"] == "Chuseok" and "Alternative" in en["2026-10-05"]


def test_range_years_and_none():
    h = holidays.between("KR", dt.date(2026, 12, 20), dt.date(2027, 1, 5), "ko")
    assert set(h) == {"2026-12-25", "2027-01-01"}
    assert holidays.between(None, *Y26, "en") == {} and holidays.between("", *Y26) == {}
    assert holidays.between("ZZ", *Y26, "ko") == {}


def test_country_follows_language_and_file_wins():
    write_cfg({"lang": "ko"})
    assert config.load()["holiday_country"] == "KR"
    write_cfg({"lang": "en"})
    assert config.load()["holiday_country"] is None
    write_cfg({"lang": "ko", "holiday_country": None})
    assert config.load()["holiday_country"] is None
    write_cfg({"lang": "en", "holiday_country": "US"})
    assert config.load()["holiday_country"] == "US"


def test_save_keeps_following_language():
    write_cfg({"lang": "ko", "vault": "/x"})
    config.save(config.load())
    assert "holiday_country" not in config.load_raw()


@pytest.fixture
def at_now(monkeypatch):
    monkeypatch.setattr(util, "now", lambda: NOW)  # 2026-12-04


def test_view_payload_kr(at_now):
    v = app.App("work").view()
    assert v["settings"]["holiday_country"] == "KR"
    assert v["holidays"]["2026-12-25"] == "기독탄신일"
    assert min(v["holidays"]) >= "2026-10-25" and max(v["holidays"]) <= "2027-01-31"
    assert "2027-01-01" in v["holidays"]
    assert "2026-02-17" in app.App("work").view({"hol_from": "2026-02-01"})["holidays"]


def test_view_payload_en_is_empty(at_now):
    write_cfg({"lang": "en"})
    v = app.App("work").view()
    assert v["holidays"] == {} and v["settings"]["holiday_country"] is None


def test_settings_save_holiday_country(at_now):
    a = app.App("work")
    assert a.settings_save({"holiday_country": "us"})["holiday_country"] == "US"
    assert config.load_raw()["holiday_country"] == "US" and "2026-12-25" in a.view()["holidays"]
    assert a.settings_save({"holiday_country": ""})["holiday_country"] is None
    assert a.view()["holidays"] == {}
    assert a.settings_save({"holiday_country": "auto"})["holiday_country"] == "KR"
    assert "holiday_country" not in config.load_raw()
    with pytest.raises(ValueError):
        a.settings_save({"holiday_country": "ZZ"})
