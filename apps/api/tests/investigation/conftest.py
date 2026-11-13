import sys
from pathlib import Path

# Reuse the synthetic site from the acquisition tests.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "acquisition"))
