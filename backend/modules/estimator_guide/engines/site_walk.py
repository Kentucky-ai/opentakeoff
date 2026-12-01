"""Compatibility alias for the Flooring suite's site_walk workflow."""
import sys
from suites.flooring.engines import site_walk as _moved
sys.modules[__name__] = _moved
