"""Write the two synthetic GDS/selection pairs for the physical acceptance rows."""

import argparse
import hashlib
import json
from pathlib import Path

from klayout import db


def write_control(directory, name, width, height, device_width):
    """Fixture dimensions are in micrometres. Both device boxes are 100 µm tall."""
    layout = db.Layout()
    layout.dbu = 0.001
    top = layout.create_cell("TOP")
    top.shapes(layout.layer(100, 0)).insert(db.Box(0, 0, width * 1000, height * 1000))
    leaf = layout.create_cell("DEVICE")
    content = leaf.shapes(layout.layer(1, 0))
    # Two 1 µm squares make the drawn area different from the footprint.
    content.insert(db.Box(0, 0, 1000, 1000))
    content.insert(
        db.Box((device_width - 1) * 1000, 99000, device_width * 1000, 100000)
    )
    top.insert(db.CellInstArray(leaf, db.Trans(5000, 0)))

    options = db.SaveLayoutOptions()
    options.gds2_write_timestamps = False
    stream = layout.write_bytes(options)
    (directory / f"{name}.gds").write_bytes(stream)
    selection = {
        "kind": "control",
        "gds_sha256": hashlib.sha256(stream).hexdigest(),
        "top": "TOP",
        "boundary_layer": [100, 0],
        "instances": [
            {
                "path": [[0, 0]],
                "master": "DEVICE",
                "device_class": "mos",
                "lvs_device": "M1",
            }
        ],
    }
    (directory / f"{name}.json").write_text(json.dumps(selection, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    directory.mkdir(parents=True, exist_ok=True)
    write_control(directory, "oversize", 200, 160, 150)
    write_control(directory, "underused", 250, 100, 90)


if __name__ == "__main__":
    main()
