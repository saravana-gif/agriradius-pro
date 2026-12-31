"""Crop and irrigation inside ONE piece of land (a survey number).

Reuses the app's existing detectors unchanged; only the area measured
is different. Satellite pixels are 10 m (about 40 to the acre), so
small plots are mostly edge - callers should show SMALL_AC warnings.
"""

import ee
import json
import streamlit as st

from core.result_cache import saved_result

SQM_PER_ACRE = 4046.86
SMALL_AC = 1.0


def _areas(masks, geom):
    """{name: acres} for {name: mask} in a single Earth Engine call."""
    img = ee.Image.cat([
        ee.Image.pixelArea().updateMask(m.select([0]).unmask(0).gt(0))
        .rename(k) for k, m in masks.items()])
    v = img.reduceRegion(reducer=ee.Reducer.sum(), geometry=geom, scale=10,
                         maxPixels=1e9, tileScale=4).getInfo()
    return {k: round((v.get(k) or 0) / SQM_PER_ACRE, 2) for k in masks}


@saved_result()
@st.cache_data(show_spinner="Reading satellite crop signals...", ttl=3600)
def crop_acres(lat, lon, radius_km, year, geometry_json):
    """Acres by detector. lat/lon/radius only label the saved result."""
    from gee.dynamic_world import dw_crops_mask
    from gee.maize import maize_mask
    from gee.paddy import paddy_mask
    from gee.plantation import banana_mask, plantation_mask

    geom = ee.Geometry(json.loads(geometry_json))
    s, e = f"{year}-01-01", f"{year}-12-31"
    return _areas({
        "cropland": dw_crops_mask(geom, s, e),
        "coconut_arecanut": plantation_mask(geom, year),
        "banana": banana_mask(geom, year),
        "maize": maize_mask(geom, year),
        "paddy": paddy_mask(geom, s, e),
    }, geom)


@saved_result()
@st.cache_data(show_spinner="Reading irrigation signals...", ttl=3600)
def irrigation_acres(lat, lon, radius_km, year, geometry_json, district):
    """Acres green through summer, and where 2+ methods agree."""
    from gee import irrigation as ir

    geom = ee.Geometry(json.loads(geometry_json))
    ndvi, ndmi, _ = ir.thresholds([district])
    score, _report = ir.evidence_score(geom, year, ndvi, ndmi)
    if score is None:
        raise RuntimeError("no irrigation method was available")
    return _areas({
        "summer_green": ir.summer_green_mask(geom, year, ndvi, ndmi),
        "two_methods": score.gte(2),
    }, geom)
