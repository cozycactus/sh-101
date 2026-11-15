import pathlib
import sys

SYNTH = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYNTH))            # sc
sys.path.insert(0, str(SYNTH.parent))     # rc
