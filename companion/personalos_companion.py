

"""Legacy optional entry point. The maintained companion lives in the backend.

The backend and the application UI never call this wrapper.
"""
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    backend = Path(__file__).resolve().parents[1] / "backend"
    os.chdir(backend)
    os.execv(sys.executable, [sys.executable, "-m", "app.desktop.companion", *sys.argv[1:]])
