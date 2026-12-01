"""Premium's shared arithmetic-only quantity evaluator.

Legacy estimate templates keep their zero-denominator behavior. Generic build-up
formulas use strict=True so missing inputs and arithmetic failures need review.
No attributes, indexing, comprehensions, imports or arbitrary calls are evaluated.
"""
from __future__ import annotations

import ast
import math
import os


class FormulaError(ValueError):
    pass


FORMULA_NAMES = ("area_sf", "area_sy", "perimeter_lf", "wall_sf", "count", "rooms", "conditions", "volume_cy")
_FUNCS = {"ceil": math.ceil, "floor": math.floor, "round": round, "min": min, "max": max}
_BINOPS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
           ast.Div: lambda a, b: a / b if b else 0.0, ast.FloorDiv: lambda a, b: a // b if b else 0.0,
           ast.Mod: lambda a, b: a % b if b else 0.0,
           ast.Pow: lambda a, b: a ** b if abs(b) <= 4 and abs(a) < 1e6 else _too_big()}


def _too_big():
    raise FormulaError("exponents are limited to 4")


def _eval(node, env, strict):
    if isinstance(node, ast.Expression):
        return _eval(node.body, env, strict)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise FormulaError(f"unknown name in quantity formula: {node.id}")
        return float(env[node.id])
    if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
        left, right = _eval(node.left, env, strict), _eval(node.right, env, strict)
        if strict and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
            raise FormulaError("division by zero in quantity formula")
        return float(_BINOPS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = _eval(node.operand, env, strict)
        return -v if isinstance(node.op, ast.USub) else v
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS
            and not node.keywords and 1 <= len(node.args) <= 4):
        args = [_eval(a, env, strict) for a in node.args]
        if node.func.id in ("ceil", "floor") and len(args) != 1:
            raise FormulaError(f"{node.func.id}() takes one value")
        if node.func.id == "round":
            if len(args) > 2:
                raise FormulaError("round() takes a value and optional integer precision")
            if len(args) == 2:
                if not math.isfinite(args[1]) or not args[1].is_integer() or abs(args[1]) > 12:
                    raise FormulaError("round precision must be an integer between -12 and 12")
                args[1] = int(args[1])
        if node.func.id in ("min", "max") and len(args) < 2:
            raise FormulaError(f"{node.func.id}() takes at least two values")
        return float(_FUNCS[node.func.id](*args))
    raise FormulaError("quantity formulas may use numbers, + − × ÷, parentheses, "
                            "ceil/floor/round/min/max and: " + ", ".join(FORMULA_NAMES))


_DIMENSIONS = {"scalar": (0, 0), "length": (1, 0), "area": (2, 0), "volume": (3, 0), "count": (0, 1)}


def _dimension(node, names):
    if isinstance(node, ast.Expression):
        return _dimension(node.body, names)
    if isinstance(node, ast.Constant):
        return (0, 0)
    if isinstance(node, ast.Name):
        return _DIMENSIONS[names.get(node.id, "scalar")]
    if isinstance(node, ast.UnaryOp):
        return _dimension(node.operand, names)
    if isinstance(node, ast.BinOp):
        left, right = _dimension(node.left, names), _dimension(node.right, names)
        if isinstance(node.op, (ast.Add, ast.Sub, ast.Mod)):
            if left != right:
                raise FormulaError("quantity formula combines incompatible dimensions")
            return left
        if isinstance(node.op, (ast.Mult, ast.Div, ast.FloorDiv)):
            sign = 1 if isinstance(node.op, ast.Mult) else -1
            return tuple(a + sign * b for a, b in zip(left, right))
        if isinstance(node.op, ast.Pow):
            if right != (0, 0) or not isinstance(node.right, ast.Constant) or type(node.right.value) is not int:
                raise FormulaError("dimensional powers require a constant integer exponent")
            return tuple(value * node.right.value for value in left)
    if isinstance(node, ast.Call):
        operands = [_dimension(arg, names) for arg in node.args]
        if node.func.id in ("min", "max") and any(value != operands[0] for value in operands):
            raise FormulaError("min/max combine incompatible dimensions")
        if node.func.id == "round" and len(operands) > 1 and operands[1] != (0, 0):
            raise FormulaError("round precision must be dimensionless")
        return operands[0]
    raise FormulaError("unsupported dimensional arithmetic")


def eval_formula(expr: str, env: dict, *, strict: bool = False, dimensions: dict | None = None,
                 expected_dimension: str | None = None) -> float:
    expr = str(expr or "").strip()
    if not expr:
        raise FormulaError("empty quantity formula")
    if len(expr) > 200:
        raise FormulaError("quantity formulas are limited to 200 characters")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        raise FormulaError(f"can't read the quantity formula '{expr}'")
    try:
        v = _eval(tree, env, strict)
    except FormulaError:
        raise
    except (ArithmeticError, TypeError, ValueError) as exc:
        raise FormulaError("that quantity formula doesn't produce a number") from exc
    if not math.isfinite(v):
        raise FormulaError("that quantity formula doesn't produce a number")
    try:
        if dimensions is not None or expected_dimension is not None:
            dimension = _dimension(tree, dimensions or {})
            if expected_dimension and dimension != _DIMENSIONS[expected_dimension]:
                raise FormulaError("quantity formula result has an incompatible dimension")
    except FormulaError:
        _shadow(expr, dimensions, expected_dimension, accepted=False)
        raise
    _shadow(expr, dimensions, expected_dimension, accepted=True)
    return round(v, 4)


def _shadow(expr, dimensions, expected_dimension, *, accepted):
    # Default ON; an explicit opt-out avoids Pint import and registry work.
    # Enforcement is intentionally not wired to any flag in this shadow phase.
    if os.environ.get("OTP_PREMIUM_DIMENSION_SHADOW", "1") != "1":
        return
    try:
        from dimension_shadow import observe_formula
        observe_formula(expr, dimensions, expected_dimension, legacy_accepted=accepted)
    except Exception:
        pass  # A shadow dependency can never change estimating results.


def check_formula(expr: str) -> None:
    eval_formula(expr, {k: 1.0 for k in FORMULA_NAMES})


def measure_env(measure, room_count=0):
    """Only stated measures/parameters are available; missing never becomes zero."""
    names = ("area_sf", "perimeter_lf", "wall_sf", "count", "volume_cy", "joint_lf",
             "seam_lf", "band_lf", "steps", "nosing_lf", "stair_sf", "landing_sf", "stringer_lf")
    result = {name: float(value) for name in names if (value := getattr(measure, name, None)) is not None}
    params = getattr(measure, "params", {}) or {}
    from measurement_metadata import current_quantity, usable_parameter
    result = {name: value for name, value in result.items() if current_quantity(measure, name)}
    if "area_sf" in result:
        result["area_sy"] = result["area_sf"] / 9
    usable = set(params)
    for name, metadata in (getattr(measure, "parameter_metadata", {}) or {}).items():
        try:
            usable_parameter(name, metadata)
        except ValueError as error:
            usable.discard(name)
    # Named parameters cannot overwrite measured quantities or counters.
    result.update({key: float(value) for key, value in params.items() if key in usable and key not in (*names, "area_sy", "rooms", "conditions")})
    result.update(rooms=room_count, conditions=1)
    if os.environ.get("OTP_PREMIUM_DIMENSION_SHADOW", "1") == "1":
        try:
            from dimension_shadow import observe_measure
            from measurement_metadata import MEASURE_UNITS
            specs = {**MEASURE_UNITS, "area_sy": ("area", "yd2"), "rooms": ("count", "each"), "conditions": ("count", "each")}
            specs.update({name: (meta.dimension, meta.unit) for name, meta in measure.parameter_metadata.items()})
            observe_measure(result, specs)
        except Exception:
            pass  # Observations cannot change usable inputs or missing-state semantics.
    return result


def measure_dimensions(measure):
    from measurement_metadata import MEASURE_UNITS
    names = {name: spec[0] for name, spec in MEASURE_UNITS.items()}
    names.update(area_sy="area", rooms="count", conditions="count")
    names.update({name: metadata.dimension for name, metadata in measure.parameter_metadata.items()})
    # Legacy feet parameters retain their established internal unit meaning.
    names.update({name: "length" for name in measure.params if name.endswith("_ft") and name not in names})
    return names
