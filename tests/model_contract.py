"""Verify the shipped anatomical GLB contract without modifying the asset."""
import json
import os
import struct
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("AURASCAN_DATA", tempfile.mkdtemp(prefix="ll-model-aura-"))
os.environ.setdefault("LEARNLIVE_DATA", tempfile.mkdtemp(prefix="ll-model-data-"))
sys.path.insert(0, "aurascan")
from app import brain_content  # noqa: E402

root = Path(__file__).resolve().parents[1]
path = root / "public/models/brain.glb"
data = path.read_bytes()
assert data[:4] == b"glTF"
length, kind = struct.unpack_from("<II", data, 12)
assert kind == 0x4E4F534A
model = json.loads(data[20:20 + length])
extensions = set(model.get("extensionsUsed", []))
assert "EXT_meshopt_compression" in extensions
assert "KHR_mesh_quantization" in extensions
structures = brain_content.structures_with_nodes()
required = {"frontal-lobe", "parietal-lobe", "temporal-lobe", "occipital-lobe", "cerebellum", "brainstem", "hippocampus", "amygdala", "thalamus", "hypothalamus"}
by_id = {item["id"]: item for item in structures}
assert required <= set(by_id)
for identifier in required:
    assert by_id[identifier]["node_names"], f"No GLB meshes mapped for {identifier}"
for name in ("ATTRIBUTION.md", "BodyParts3D-LICENSE.txt", "model-manifest.json"):
    assert (root / "public/models" / name).is_file(), name
attribution = (root / "public/models/ATTRIBUTION.md").read_text(encoding="utf-8")
assert "BodyParts3D" in attribution and "CC BY-SA 2.1" in attribution
print(f"PASS: {len(model.get('nodes', []))} GLB nodes; all {len(required)} required structure groups mapped; license metadata present")
