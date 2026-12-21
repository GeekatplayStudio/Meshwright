"""Run python -m scripts.make_fur_samples DIRECTORY to compare tips and bridge spans."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import trimesh

from engine.service import MeshService


def generate(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        body = Path(tmp) / "base.stl"
        trimesh.creation.box((16, 16, 2)).export(body)
        service = MeshService()
        service.remember_saves = False
        service.load(str(body))
        for tip in (.4, .8, 1.2):
            path = directory / f"fur-tip-{tip:.1f}mm.3mf"
            area = {"name": f"{tip:.1f} mm tips", "style": "toothbrush", "side": "+z",
                    "length_mm": 6, "root_mm": 1.2, "tip_mm": tip, "density": 6.25}
            result = service.export_fur(str(path), [area])
            print(path, result["areas"][0]["count"], "strands")

        body = Path(tmp) / "bridge-base.stl"
        trimesh.creation.box((8, 10, 10)).export(body)
        service.load(str(body))
        for span in (10, 20, 30):
            path = directory / f"hair-bridge-{span}mm.3mf"
            area = {"name": f"{span} mm bridges", "style": "hair", "side": "+x",
                    "length_mm": span, "density": 25, "line_mm": .4,
                    "layer_mm": .2, "first_layer_mm": .2}
            result = service.export_fur(str(path), [area])
            print(path, result["areas"][0]["count"], "bridges")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    generate(parser.parse_args().directory)
