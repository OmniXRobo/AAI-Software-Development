"""AAI Software Development - offline, multi-agent enterprise software factory."""

__version__ = "1.0.26"
PRODUCT_NAME = "AAI Software Development"

from .winproc import hide_consoles as _hide_consoles

_hide_consoles()  # fix v27: no console window for each program AAI starts on Windows (see winproc.py)
