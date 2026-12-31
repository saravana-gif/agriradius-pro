"""Brand look: files present, colours as in the style guide, one frame."""

import tomllib

import config
from ui import brand


def test_logo_files_exist():
    for p in (config.LOGO_PATH, config.LOGO_SVG_PATH, config.LEAF_SVG_PATH,
              config.FAVICON_PATH):
        assert p.stat().st_size > 0


def test_theme_uses_the_guide_colours():
    with open(config.PROJECT_ROOT / ".streamlit" / "config.toml", "rb") as f:
        theme = tomllib.load(f)["theme"]
    assert theme["primaryColor"] == brand.SUNSET == "#FF7F00"
    assert theme["textColor"] == brand.DECCAN_BLACK == "#212721"
    assert theme["backgroundColor"] == brand.WHITE


def test_every_page_applies_the_brand():
    pages = [config.PROJECT_ROOT / "app.py",
             *(config.PROJECT_ROOT / "pages").glob("*.py")]
    assert len(pages) >= 4
    for p in pages:
        text = p.read_text(encoding="utf-8")
        assert "brand.apply()" in text and "FAVICON_PATH" in text, p.name


def test_frame_polygon_is_balanced():
    poly = brand._notched_frame("8px")
    assert poly.count(",") == 35              # 4 corners x 9 points
    assert poly.count("(") == poly.count(")")


def test_marker_icons_survive_streamlit_folium():
    """folium 1.1.0 with streamlit-folium 0.29 loses them: every label
    and pin becomes a default blue pin."""
    import folium
    import streamlit_folium

    m = folium.Map([12, 77])
    folium.Marker([12, 77], icon=brand.pin()).add_to(m)
    m.get_root().render()
    assert "setIcon" in streamlit_folium._get_map_string(m)
