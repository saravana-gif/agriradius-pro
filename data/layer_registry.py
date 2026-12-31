"""Layer registry - single source of truth for all map layers.

The Layer Manager UI and the map renderer both build themselves from
this configuration. To add a new layer, register it here; never
hardcode layer lists in the UI.
"""

# --- Basemaps ---
# "attr" of None means folium's built-in tile set.
BASEMAPS = {
    "OpenStreetMap": {
        "tiles": "OpenStreetMap",
        "attr": None,
    },
    "Satellite": {
        "tiles": "https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}",
        "attr": "Google Satellite",
    },
    "Terrain": {
        "tiles": "https://mt1.google.com/vt/lyrs=p&x={x}&y={y}&z={z}",
        "attr": "Google Terrain",
    },
}

# --- Overlay layers, grouped by category ---
# id      : unique key used in session state and by the renderer
# label   : text shown in the Layer Manager
# default : visible on first load?
LAYERS = {
    "Analysis": [
        {"id": "marker", "label": "Location Marker", "default": True},
        {"id": "buffer", "label": "Buffer Zone", "default": True},
        {"id": "dynamic_world", "label": "Dynamic World Land Cover",
         "default": False},
        {"id": "cropland_confidence", "label": "Cropland Confidence",
         "default": False},
        {"id": "paddy", "label": "Paddy Fields (radar)",
         "default": False},
        {"id": "plantation", "label": "Plantations (coconut/arecanut)",
         "default": False},
        {"id": "banana", "label": "Banana (likely)",
         "default": False},
        {"id": "maize", "label": "Maize / kharif crop (likely)",
         "default": False},
        {"id": "worldcereal", "label": "WorldCereal Cropland (ESA)",
         "default": False},
        {"id": "coconut_survey",
         "label": "Coconut - govt crop survey (measured)",
         "default": False},
        {"id": "field_parcels",
         "label": "Field parcels - individual fields (FTW, by size)",
         "default": False},
    ],
    "Forest vs farmland": [
        {"id": "plantation_net",
         "label": "Plantation NET of forest (forest removed)",
         "default": False},
        {"id": "forest_cover",
         "label": "Forest - natural vs planted (JRC GFC2020)",
         "default": False},
        {"id": "farmland_trees",
         "label": "Farmland trees (tree crops, not forest)",
         "default": False},
    ],
    "Irrigation": [
        {"id": "irrigation_evidence",
         "label": "Irrigation confidence - methods agreeing (0-5)",
         "default": False},
        {"id": "irrigation_summer",
         "label": "Irrigated cropland - summer green (satellite)",
         "default": False},
        {"id": "irrigation_events",
         "label": "Irrigation events - radar (sees through cloud)",
         "default": False},
        {"id": "irrigation_water_source",
         "label": "Canal/tank-fed vs borewell-fed (inferred)",
         "default": False},
        {"id": "irrigation_command",
         "label": "Canal command areas (India-WRIS)",
         "default": False},
        {"id": "irrigation_multicrop",
         "label": "Multi-crop land (2+ crops/yr, irrigation proxy)",
         "default": False},
        {"id": "irrigation_lgrip",
         "label": "LGRIP30 irrigated vs rain-fed (30 m)",
         "default": False},
        {"id": "irrigation_worldcereal",
         "label": "WorldCereal irrigation (lower bound)",
         "default": False},
        {"id": "irrigation_source",
         "label": "Irrigation source by district (govt stats)",
         "default": False},
    ],
    "Allied Sectors": [
        {"id": "aquaculture", "label": "Aquaculture ponds (satellite)",
         "default": False},
    ],
    "Soil": [
        {"id": "soil_ph", "label": "Soil pH (painted)",
         "default": False},
        {"id": "soil_oc", "label": "Soil Organic Carbon (painted)",
         "default": False},
        {"id": "soil_n", "label": "Soil Nitrogen (painted)",
         "default": False},
        {"id": "shc", "label": "SHC measured soil-test (district)",
         "default": False},
    ],
    "Administrative": [
        {"id": "villages", "label": "Villages (in buffer)", "default": False},
        {"id": "survey_numbers",
         "label": "Survey numbers (click land for details)",
         "default": False, "on_map": True},     # switch above the map
    ],
}


def default_visibility():
    """Return {layer_id: default_visible} for every registered layer."""
    return {
        layer["id"]: layer["default"]
        for layers in LAYERS.values()
        for layer in layers
    }


def all_layer_ids():
    """Return every registered layer id."""
    return list(default_visibility().keys())
