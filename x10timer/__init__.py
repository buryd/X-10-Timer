"""X10 Shack Timer — a Windows replacement for the X10 MT14A mini timer."""

import os
import sys

__version__ = "1.0.0"

# Vendored pyserial, so the shack PC does not need a network install.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_VENDOR = os.path.join(_ROOT, "vendor")
if os.path.isdir(_VENDOR) and _VENDOR not in sys.path:
    sys.path.insert(0, _VENDOR)
