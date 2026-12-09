#!/usr/bin/env python3
"""Record exact prepared source and binary hashes immediately after a build."""
import hashlib
import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
arch = sys.argv[1]
if arch not in ("64", "32"):
    sys.exit("Architecture must be 64 or 32")
wine = root / "upstream/proton/wine"
state = json.loads((wine / ".g29-prepared.json").read_text())
for relative, expected in state["outputs"].items():
    if hashlib.sha256((wine / relative).read_bytes()).hexdigest() != expected:
        sys.exit(f"Source changed after preparation: {relative}")
binary = root / f"build/wine{arch}/dlls/winebus.sys/winebus.so"
result = {"inputs": state["inputs"], "outputs": state["outputs"],
          "artifact_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
          "sdk": json.loads((root / "sources.json").read_text())["sdk"]}
(root / f"build/wine{arch}/g29-build-source.json").write_text(json.dumps(result, indent=2) + "\n")
