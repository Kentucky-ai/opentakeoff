"""Versioned quantity recipes; clone into the existing company library to bind costs.

No prices, productivity guesses, assembly heights or automatic framing counts.
"""
import copy


def parameter(label, dimension="scalar", unit="1"):
    return {"label": label, "dimension": dimension, "unit": unit, "required": True}


CATALOG = {
    "drywall_board_purchase": {"name": "Drywall board purchase", "trade": "drywall", "measure_kind": "area",
        "description": "Net authored wall area × stated sides and layers ÷ stated board area. Explicit waste applies once; matching product needs round at job level. Bind a company cost per sheet. No stud or fastener counts.",
        "parameter_definitions": {"sides": parameter("Sides"), "layers": parameter("Board layers"),
            "sheet_width_ft": parameter("Board width", "length", "ft"), "sheet_length_ft": parameter("Board length", "length", "ft")},
        "components": [{"item": "Drywall board", "role": "finish", "unit": "sheet", "basis": "formula",
            "qty_formula": "wall_sf * sides * layers / (sheet_width_ft * sheet_length_ft)",
            "formula_dimension": "scalar", "formula_unit": "1", "coverage": 1, "cost_category": "material"}]},
    "paint_surface": {"name": "Coated wall surface", "trade": "paint", "measure_kind": "area",
        "description": "Measured wall SF × stated coat count. Bind company costs and coverage for the product you use.",
        "parameter_definitions": {"coat_count": parameter("Coats")},
        "components": [{"item": "Wall coating", "role": "finish", "unit": "sf", "basis": "formula", "qty_formula": "wall_sf * coat_count", "formula_dimension": "area", "formula_unit": "ft2", "cost_category": "material"}]},
    "drywall_board_layers": {"name": "Installed drywall board area", "trade": "drywall", "measure_kind": "area",
        "description": "Measured wall SF × stated sides × stated layers. This recipe reports area; board sizes, opening policy and purchase rounding require their own method.",
        "parameter_definitions": {"sides": parameter("Sides"), "layers": parameter("Board layers")},
        "components": [{"item": "Installed drywall board", "role": "finish", "unit": "sf", "basis": "formula", "qty_formula": "wall_sf * sides * layers", "formula_dimension": "area", "formula_unit": "ft2", "cost_category": "material"}]},
    "concrete_volume": {"name": "Concrete from stated depth", "trade": "concrete", "measure_kind": "volume",
        "description": "Measured net area × stated depth, converted once to cubic yards. Missing depth remains unresolved.",
        "parameter_definitions": {"depth_ft": parameter("Depth", "length", "ft")},
        "components": [{"item": "Concrete volume", "role": "finish", "unit": "cy", "basis": "volume_cy", "cost_category": "material"}]},
    "electrical_devices": {"name": "Measured electrical devices", "trade": "electrical", "measure_kind": "count",
        "description": "One item per saved count. Counts do not require physical scale. Bind the device and installation costs from your company library.",
        "parameter_definitions": {},
        "components": [{"item": "Electrical device", "role": "finish", "unit": "ea", "basis": "count", "cost_category": "material"}]},
    # flooring (retest 16: a Flooring company read "No recipes for your trades yet")
    "flooring_floor_area": {"name": "Floor finish area", "trade": "flooring", "measure_kind": "area",
        "description": "Measured floor SF, one to one. Explicit waste applies once. Bind your flooring product's cost and its install labor.",
        "parameter_definitions": {},
        "components": [{"item": "Floor finish", "role": "finish", "unit": "sf", "basis": "area_sf", "cost_category": "material"}]},
    "flooring_wall_base": {"name": "Wall base along the run", "trade": "flooring", "measure_kind": "linear",
        "description": "Measured LF of base, one to one. Openings and outside corners are not assumed. Bind your base product's cost and its install labor.",
        "parameter_definitions": {},
        "components": [{"item": "Wall base", "role": "finish", "unit": "lf", "basis": "perimeter_lf", "cost_category": "material"}]},
}


def get(identifier):
    if identifier not in CATALOG:
        from fastapi import HTTPException
        raise HTTPException(404, "Assembly starter not found")
    return {"id": identifier, "version": "1", "params": {}, **copy.deepcopy(CATALOG[identifier])}


def catalog():
    return [get(identifier) for identifier in CATALOG]
