"""Compatibility alias for the Flooring suite's bound extraction adapter."""
import sys

from suites.flooring import extraction as _moved

sys.modules[__name__] = _moved
