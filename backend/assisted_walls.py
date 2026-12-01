"""Compatibility alias for the Drywall suite's authored wall workflow."""
import sys

from suites.drywall import walls as _moved

sys.modules[__name__] = _moved
