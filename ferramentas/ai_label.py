"""Keeps the AI-generated content label that Tripo writes into every GLB it exports.

Tripo puts it in the glTF `asset.extras` (an `AIGC` field with `"Label": "1"`), and its terms
forbid removing labels or metadata that mark an output as AI-generated. trimesh rewrites the
file when tratar.py exports a finished model and drops `asset.extras`, so this copies it back.
Only the JSON chunk changes: the binary chunk (geometry and textures) is kept byte for byte.

    python ferramentas/ai_label.py          # relabels every finished model that came from Tripo
"""

import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JSON_CHUNK, MAGIC = 0x4E4F534A, b"glTF"


def read_glb(path):
    """Returns (json document, the bytes of every chunk after the JSON one)."""
    data = Path(path).read_bytes()
    if data[:4] != MAGIC:
        raise ValueError(f"{path} is not a GLB file")
    length, kind = struct.unpack_from("<II", data, 12)
    if kind != JSON_CHUNK:
        raise ValueError(f"{path}: the first chunk is not JSON")
    return json.loads(data[20:20 + length]), data[20 + length:]


def write_glb(path, document, rest):
    text = json.dumps(document, separators=(",", ":"), ensure_ascii=False).encode()
    text += b" " * (-len(text) % 4)  # chunks are 4-byte aligned; JSON pads with spaces
    total = 12 + 8 + len(text) + len(rest)
    Path(path).write_bytes(MAGIC + struct.pack("<II", 2, total) + struct.pack("<II", len(text), JSON_CHUNK)
                           + text + rest)


def ai_label(path):
    """The Tripo label of a GLB, or None."""
    document, _ = read_glb(path)
    extras = document.get("asset", {}).get("extras", {})
    return extras if "AIGC" in extras else None


def copy_ai_label(sources, target):
    """Copies the label of the first source that has one into `target`. Returns the label copied."""
    label = next((found for source in sources if (found := ai_label(source))), None)
    if label is None:
        raise ValueError(f"none of {[str(s) for s in sources]} carries an AI-generated content label")
    document, rest = read_glb(target)
    document.setdefault("asset", {}).setdefault("extras", {}).update(label)
    write_glb(target, document, rest)
    return label


def tripo_sources(piece):
    """The texture is what the finished model looks like, so its label comes first."""
    return [ROOT / "assets/tripo" / piece / "textura.glb", ROOT / "assets/tripo" / piece / "malha.glb"]


if __name__ == "__main__":
    pieces = sys.argv[1:] or sorted(p.name for p in (ROOT / "assets/tripo").iterdir() if p.is_dir())
    for piece in pieces:
        target = ROOT / "assets/modelos" / f"{piece}.glb"
        label = copy_ai_label(tripo_sources(piece), target)
        print(f"{target.relative_to(ROOT)}: labelled, {json.loads(label['AIGC'])['ProduceID']}")
