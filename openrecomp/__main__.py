import sys
from pathlib import Path

from . import updater


if __name__ == "__main__":
    # Before Qt is loaded: while the update is being installed this process must be gone again at once.
    if updater.hold_start(Path(__file__).resolve().parent.parent):
        sys.exit(0)
    from .app import main
    sys.exit(main())
