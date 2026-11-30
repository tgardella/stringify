import pytest
from stringify.config import Settings, SettingsError, ThreadColor


def test_defaults_and_derived():
    s = Settings()
    assert s.grid_size() == round(500 / 1.75)
    assert s.effective_min_skip() == 288 // 12
    assert abs(s.width_cells() - 0.41 / 1.75) < 1e-9
    assert s.board_hex() == "#FFFFFF"


def test_roundtrip_ignores_unknown():
    s = Settings.from_dict({**Settings(num_pins=200).to_dict(), "bogus": 1})
    assert s.num_pins == 200


@pytest.mark.parametrize("kw", [dict(num_pins=2), dict(thread_width_mm=0), dict(board="red"),
    dict(num_pins=10, min_pin_skip=6), dict(target_lines=0), dict(chunk_size=0), dict(cell_mm=-1)])
def test_invalid_settings_raise(kw):
    with pytest.raises(SettingsError):
        Settings(**kw).validate()


def test_threadcolor_validates_hex():
    assert ThreadColor("Red", "#ff0000").hex == "#FF0000"
    with pytest.raises(ValueError):
        ThreadColor("Bad", "red")


def test_auto_skip_and_defaults_valid():
    Settings().validate()
    assert Settings(num_pins=5).effective_min_skip() == 1
    assert Settings(min_pin_skip=7).effective_min_skip() == 7
    assert Settings(board="black").board_hex() == "#000000"
