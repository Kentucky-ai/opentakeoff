"""Shim: this module moved to suites/flooring/attic_stock.py (the Flooring suite).

The module object is aliased, not copied, so `from modules.estimator_guide import attic_stock`,
monkeypatching and identity checks behave exactly as before.
"""
import sys

from suites.flooring import attic_stock as _moved

sys.modules[__name__] = _moved
