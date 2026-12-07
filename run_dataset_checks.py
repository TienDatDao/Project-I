"""Run Project I's dataset cells from main.ipynb with the project Python."""

import argparse
import json
import os
from pathlib import Path


BUILD_CELLS = (
    "label-pair-audit",
    "label-parser",
    "canonical-builder",
    "canonical-export",
    "formats-builder",
    "formats-export",
)
CHECK_CELLS = (
    "pretrain-validation",
    "pretrain-guard-tests",
    "pretrain-reporting",
    "pretrain-run",
)


def main():
    parser = argparse.ArgumentParser(description="Xuất và kiểm thử dữ liệu Project I.")
    parser.add_argument("--check-only", action="store_true", help="Kiểm tra bản xuất đã có.")
    parser.add_argument("--formats-dir", type=Path, help="Thư mục chứa ba bản xuất.")
    args = parser.parse_args()

    project = Path(__file__).resolve().parent
    notebook = project / "main.ipynb"
    with notebook.open(encoding="utf-8") as stream:
        cells = {cell["id"]: cell for cell in json.load(stream)["cells"] if cell["cell_type"] == "code"}

    os.chdir(project)
    namespace = {"__name__": "__main__", "FORMATS_DIR_OVERRIDE": args.formats_dir}
    selected = CHECK_CELLS if args.check_only else BUILD_CELLS + CHECK_CELLS
    for cell_id in selected:
        print(f"[{cell_id}]", flush=True)
        source = "".join(cells[cell_id]["source"])
        exec(compile(source, f"{notebook.name}::{cell_id}", "exec"), namespace)


if __name__ == "__main__":
    main()
