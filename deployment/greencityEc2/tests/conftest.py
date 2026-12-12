import sys
from pathlib import Path

# application.py sits one folder up and is not a package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
