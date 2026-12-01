"""Compatibility alias for the Flooring suite's sanity workflow."""
import sys
from suites.flooring.engines import sanity as _moved
sys.modules[__name__] = _moved
