"""Stage only the pinned English model assets and their licenses for Windows distribution."""

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from starter_assets import stage

DESTINATION = ROOT / "build" / "starter-english"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Fetch missing or damaged pinned files")
    parser.add_argument("--sidecar", action="store_true", help="Also stage beside the development sidecar")
    args = parser.parse_args()
    stage(DESTINATION, args.download)
    if args.sidecar:
        stage(DESTINATION.parents[1] / "desktop/src-tauri/binaries/starter-english", cache=DESTINATION)
    print("Verified English starter model and license files.")
