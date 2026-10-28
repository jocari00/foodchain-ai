import sys
from pathlib import Path

# Data scripts import each other as plain modules (python data/x.py), so put data/ on the path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
