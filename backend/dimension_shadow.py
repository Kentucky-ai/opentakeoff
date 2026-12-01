"""Independent, opt-in physical checks. Never computes saved quantities or money.

The empty Pint registry is populated only with definitions owned by this module.
No customer string reaches Pint's parser. Count is deliberately not dimensionless.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
from functools import lru_cache
import logging
from types import MappingProxyType

POLICY_VERSION = "opentakeoff.physical-shadow.v1"
PRECISION = 28
LOGGER = logging.getLogger(__name__)
CANONICAL = MappingProxyType({"scalar": "1", "length": "ft", "area": "ft2", "volume": "yd3", "count": "each"})
ALIASES = MappingProxyType({
    "1": "1", "ft": "ft", "lf": "ft", "in": "in", "m": "m",
    "ft2": "ft2", "sf": "ft2", "ft²": "ft2", "m2": "m2", "m²": "m2",
    "yd2": "yd2", "sy": "yd2", "yd²": "yd2", "ft3": "ft3", "ft³": "ft3",
    "yd3": "yd3", "cy": "yd3", "yd³": "yd3", "m3": "m3", "m³": "m3",
    "each": "each", "ea": "each",
})
_EXPRESSIONS = MappingProxyType({"1": "", "ft": "foot", "in": "inch", "m": "meter",
    "ft2": "foot ** 2", "m2": "meter ** 2", "yd2": "yard ** 2",
    "ft3": "foot ** 3", "yd3": "yard ** 3", "m3": "meter ** 3", "each": "each"})


@lru_cache(maxsize=1)
def _registry():
    from pint import UnitRegistry
    registry = UnitRegistry(None, non_int_type=Decimal)
    with localcontext(Context(prec=PRECISION, rounding=ROUND_HALF_EVEN)):
        for definition in ("meter = [length]", "foot = 0.3048 * meter", "inch = foot / 12",
                           "yard = 3 * foot", "each = [count]"):
            registry.define(definition)
        # Resolve fixed expressions once. Parsing untrusted strings is never allowed.
        return registry, {key: registry.Unit(expr) for key, expr in _EXPRESSIONS.items()}


class Unsupported(ValueError):
    pass


class Mismatch(ValueError):
    pass


@dataclass(frozen=True)
class DimensionCheck:
    valid: bool
    canonical_value: Decimal | None
    canonical_unit: str | None
    input_value: str
    input_unit: str
    error_code: str | None = None
    policy_version: str = POLICY_VERSION


def validate_quantity(value, source_unit: str, expected_dimension: str) -> DimensionCheck:
    """Validate a copy; Decimal/half-even/28 digits apply only to this result.

    Finite signed values up to 1e18 (and nonzero magnitudes >=1e-18) are supported.
    Negative credits are not mistaken for an invalid physical dimension. Whether
    a particular field permits negatives remains the existing domain validator's job.
    """
    original = str(value)[:80]
    unit_text = source_unit[:24] if isinstance(source_unit, str) else ""

    def fail(code):
        return DimensionCheck(False, None, None, original, unit_text, code)

    if not isinstance(expected_dimension, str) or expected_dimension not in CANONICAL:
        return fail("unsupported_dimension")
    alias = ALIASES.get(unit_text.strip().lower()) if isinstance(source_unit, str) and len(unit_text) == len(source_unit) else None
    if alias is None:
        return fail("unsupported_unit")
    if isinstance(value, bool) or not isinstance(value, (str, Decimal, int, float)):
        return fail("invalid_magnitude")
    if len(str(value)) > 80:
        return fail("invalid_magnitude")
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return fail("invalid_magnitude")
    if not number.is_finite() or number.copy_abs() > Decimal("1e18") or (number and number.copy_abs() < Decimal("1e-18")):
        return fail("invalid_magnitude")
    with localcontext(Context(prec=PRECISION, rounding=ROUND_HALF_EVEN)):
        registry, units = _registry()
        target = CANONICAL[expected_dimension]
        if units[alias].dimensionality != units[target].dimensionality:
            return fail("dimension_mismatch")
        result = registry.Quantity(number, units[alias]).to(units[target]).magnitude
        return DimensionCheck(True, +result, target, original, unit_text)


def formula_check(expression: str, dimensions: dict, expected: str | None = None) -> str:
    """Check dimensions independently; return match/mismatch/unsupported.

    This does not evaluate the formula's magnitude or redefine ceil/round, zero
    division, money, or purchase rounding. Unknown names are unsupported, never
    inferred to be scalar. AST size/grammar match the existing small formula API.
    """
    if not isinstance(expression, str) or len(expression) > 200 or len(dimensions) > 100:
        return "unsupported"
    try:
        tree = ast.parse(expression, mode="eval")
        if sum(1 for _ in ast.walk(tree)) > 200:
            return "unsupported"
        _, units = _registry()
        scalar = units["1"]

        def dimension(node):
            if isinstance(node, ast.Expression):
                return dimension(node.body)
            if isinstance(node, ast.Constant) and type(node.value) in (int, float):
                return scalar
            if isinstance(node, ast.Name):
                name = dimensions.get(node.id)
                if name not in CANONICAL:
                    raise Unsupported()
                return units[CANONICAL[name]]
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                return dimension(node.operand)
            if isinstance(node, ast.BinOp):
                left, right = dimension(node.left), dimension(node.right)
                if isinstance(node.op, (ast.Add, ast.Sub, ast.Mod)):
                    if left.dimensionality != right.dimensionality:
                        raise Mismatch()
                    return left
                if isinstance(node.op, ast.Mult):
                    return left * right
                if isinstance(node.op, (ast.Div, ast.FloorDiv)):
                    return left / right
                if isinstance(node.op, ast.Pow):
                    if (right != scalar or not isinstance(node.right, ast.Constant)
                            or type(node.right.value) is not int or abs(node.right.value) > 4):
                        raise Unsupported()
                    return left ** node.right.value
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and not node.keywords and 1 <= len(node.args) <= 4):
                name = node.func.id
                args = [dimension(arg) for arg in node.args]
                if name in ("min", "max") and len(args) >= 2:
                    if any(arg.dimensionality != args[0].dimensionality for arg in args[1:]):
                        raise Mismatch()
                    return args[0]
                if name in ("ceil", "floor") and len(args) == 1:
                    return args[0]
                if name == "round" and len(args) <= 2:
                    if len(args) == 2 and args[1] != scalar:
                        raise Mismatch()
                    return args[0]
            raise Unsupported()

        actual = dimension(tree)
        if expected is not None:
            if expected not in CANONICAL:
                raise Unsupported()
            if actual.dimensionality != units[CANONICAL[expected]].dimensionality:
                raise Mismatch()
        return "match"
    except Mismatch:
        return "mismatch"
    except (Unsupported, SyntaxError, RecursionError):
        return "unsupported"


def observe_formula(expression, dimensions, expected, *, legacy_accepted):
    """Best effort diagnostic only; never raises or logs input/formula/identity.

    No new table or audit write. A deployment may collect these fixed categories
    through its existing server logger when explicitly enabling shadow mode.
    """
    try:
        outcome = formula_check(expression, dict(dimensions or {}), expected)
        category = ("unsupported_input" if outcome == "unsupported" else
                    "agreement" if (outcome == "match") == legacy_accepted else
                    "dimension_mismatch" if legacy_accepted else "existing_convention")
    except Exception:
        # Shadow diagnostics must not turn a dependency failure into a failed bid.
        category = "engine_error"
    try:
        LOGGER.info("physical_dimension_shadow policy=%s category=%s accepted=%d",
                    POLICY_VERSION, category, int(legacy_accepted))
    except Exception:
        pass  # A logging handler is also outside the estimating authority.
    return category


def observe_measure(values, specs):
    """Inspect copies of already-usable measures, without inventing metadata."""
    counts = dict(valid=0, mismatch=0, unsupported=0, engine_error=0)
    try:
        for name, value in dict(values).items():
            spec = specs.get(name)
            if spec is None:
                counts["unsupported"] += 1
                continue
            result = validate_quantity(value, spec[1], spec[0])
            category = "valid" if result.valid else "mismatch" if result.error_code == "dimension_mismatch" else "unsupported"
            counts[category] += 1
    except Exception:
        counts["engine_error"] += 1
    try:
        LOGGER.info("physical_measure_shadow policy=%s valid=%d mismatch=%d unsupported=%d engine_error=%d",
                    POLICY_VERSION, counts["valid"], counts["mismatch"], counts["unsupported"], counts["engine_error"])
    except Exception:
        pass
    return counts
