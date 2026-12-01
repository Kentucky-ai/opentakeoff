"""Shim: this module moved to suites/flooring/trade.py (the Flooring suite).

The module object is aliased, not copied, so `from modules.estimator_guide import trade`,
monkeypatching and identity checks behave exactly as before.
"""
import sys

from suites.flooring import trade as _moved

sys.modules[__name__] = _moved
