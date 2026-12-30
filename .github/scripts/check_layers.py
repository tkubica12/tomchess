"""Inspect every layer of both public images, not just the merged filesystem."""

import hashlib
import json
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from tomchess.engines.checkpoint import SHA256

with tarfile.open(sys.argv[1]) as archive:
    images = json.load(archive.extractfile("manifest.json"))
    layers = {name for image in images for name in image["Layers"]}
    if not layers or len(images) < 2:
        raise SystemExit("Missing public images or layers")
    for name in layers:
        with tarfile.open(fileobj=archive.extractfile(name), mode="r|*") as layer:
            for item in layer:
                if not item.isfile():
                    continue
                if "maia3-5m.pt" in item.name or (
                    item.size > 1024 * 1024 and hashlib.file_digest(layer.extractfile(item), "sha256").hexdigest() == SHA256
                ):
                    raise SystemExit("Maia weights found in a public image layer")
print(f"Checked {len(layers)} public image layers.")
