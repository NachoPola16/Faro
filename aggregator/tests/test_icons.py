import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from aggregator.branding import APP_NAME

ASSETS = Path(__file__).resolve().parents[2] / "assets"
STATES = {"green": "#22c55e", "amber": "#f59e0b", "red": "#ef4444", "gray": "#9ca3af"}


def test_application_icon_is_valid_svg():
    root = ET.parse(ASSETS / "icon.svg").getroot()
    assert root.tag.endswith("svg") and root.get("viewBox") == "0 0 64 64"


@pytest.mark.parametrize("state,color", STATES.items())
def test_state_icons_are_valid_svg_with_their_colour(state, color):
    path = ASSETS / f"icon-{state}.svg"
    ET.parse(path)  # well-formed XML
    assert color in path.read_text(encoding="utf-8")


def test_each_state_icon_differs_from_the_others():
    texts = {s: (ASSETS / f"icon-{s}.svg").read_text(encoding="utf-8") for s in STATES}
    assert len(set(texts.values())) == len(STATES)


def test_ico_has_header_and_several_resolutions():
    data = (ASSETS / "icon.ico").read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1) and count >= 5


@pytest.mark.parametrize("size", [16, 24, 32, 48, 64, 128, 256, 512])
def test_application_png_sizes_exist_with_png_signature(size):
    data = (ASSETS / "png" / f"icon-{size}.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    assert (width, height) == (size, size)


@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("size", [16, 24, 32, 48])
def test_tray_icons_exist(state, size):
    assert (ASSETS / "png" / f"tray-{state}-{size}.png").is_file()


def test_no_asset_contains_the_product_name():
    needle = APP_NAME.lower().encode()
    for path in ASSETS.rglob("*"):
        if path.is_file():
            assert needle not in path.read_bytes().lower(), path
