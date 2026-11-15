"""sc (synth copper): Roland 052H398-2 scan -> smooth KiCad copper for synth board Rev-B.

Grown from pilot 1 (synth/pilot/).  rc (mechanical/roland-copper/rc) is imported for the scale-free parts.
"""
import pathlib
import sys

SYNTH = pathlib.Path(__file__).resolve().parents[1]
RC_ROOT = SYNTH.parent                       # mechanical/roland-copper (holds rc/)
if str(RC_ROOT) not in sys.path:
    sys.path.insert(0, str(RC_ROOT))
