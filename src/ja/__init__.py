"""Rolecraft's local application documents engine."""

import sys

if sys.platform == "win32":  # Visaly's own browser and Windows' certificate check (see desktop)
    from .desktop import browsers_here, trust_windows

    browsers_here()
    trust_windows()
