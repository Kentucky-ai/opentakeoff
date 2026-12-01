"""Compatibility alias for the Flooring suite's crossref workflow."""
import sys
from suites.flooring.engines import crossref as _moved
sys.modules[__name__] = _moved
