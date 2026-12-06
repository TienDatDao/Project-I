"""Rename JPG/TXT pairs to cam_XXX_YYYYYY. Preview is the default."""

import argparse
import csv
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4


ROOT = Path(__file__).resolve().parent / "processed"
FOLDERS = ("daytime-dataset/daytime", "nighttime-dataset/nighttime")
RF_SUFFIX = re.compile(r"_(?:jpg|jpeg|png)\.rf\.[0-9a-f]+$", re.IGNORECASE)
CAMERA = re.compile(r"cam_([0-9]{1,3})_([0-9]{1,6})", re.IGNORECASE)
FRAME = re.compile(r"(src_[0-9]+)_frame_([0-9]+)-?|(.+_mp4)-([0-9]+)", re.IGNORECASE)
MAX_FRAME = 999999


@dataclass(frozen=True)
class Pair:
    image: Path
    label: Path
    source: str
    frame: int


def read_pairs():
    pairs = []
    for folder in FOLDERS:
        directory = ROOT / folder
        if not directory.is_dir() or directory.resolve() != directory:
            raise ValueError(f"Thư mục không tồn tại hoặc đã được chuyển hướng: {directory}")

        files_by_stem = defaultdict(dict)
        for path in sorted(directory.iterdir()):
            suffix = path.suffix.lower()
            if suffix not in {".jpg", ".txt"}:
                continue
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Cần tệp ảnh hoặc nhãn thông thường: {path}")
            files = files_by_stem[path.stem.casefold()]
            if suffix in files:
                raise ValueError(f"Trùng tệp trong một cặp: {files[suffix]} và {path}")
            files[suffix] = path

        for files in files_by_stem.values():
            if files.keys() != {".jpg", ".txt"}:
                raise ValueError(f"Thiếu ảnh hoặc nhãn đi cùng: {next(iter(files.values()))}")

            image, label = files[".jpg"], files[".txt"]
            base = RF_SUFFIX.sub("", image.stem)
            if match := CAMERA.fullmatch(base):
                source, frame = f"cam_{int(match[1]):03d}", int(match[2])
            elif match := FRAME.fullmatch(base):
                source, frame = (match[1] or match[3]).casefold(), int(match[2] or match[4])
            else:
                raise ValueError(f"Tên tệp ngoài các mẫu hỗ trợ: {image}")
            if frame > MAX_FRAME:
                raise ValueError(f"Số khung vượt quá sáu chữ số: {image}")
            pairs.append(Pair(image, label, source, frame))
    if not pairs:
        raise ValueError(f"Không tìm thấy cặp JPG/TXT trong {ROOT}")
    return pairs


def plan_names(pairs):
    sources = {pair.source for pair in pairs}
    camera_ids = {source: int(source[4:]) for source in sources if re.fullmatch(r"cam_[0-9]{3}", source)}
    used_camera_ids = set(camera_ids.values())
    external_sources = sorted(sources - camera_ids.keys())
    available_ids = [number for number in range(1, 1000) if number not in used_camera_ids]
    if len(external_sources) > len(available_ids):
        raise ValueError("Không đủ mã camera ba chữ số cho các nguồn video.")
    aliases = dict(zip(external_sources, available_ids))
    camera_ids.update(aliases)

    next_frame = defaultdict(int)
    for pair in pairs:
        camera_id = camera_ids[pair.source]
        next_frame[camera_id] = max(next_frame[camera_id], pair.frame + 1)

    def sort_key(pair):
        expected = f"cam_{camera_ids[pair.source]:03d}_{pair.frame:06d}.jpg"
        return camera_ids[pair.source], pair.frame, pair.image.name != expected, pair.image.as_posix()

    assigned = set()
    plan = []
    for pair in sorted(pairs, key=sort_key):
        camera_id, frame = camera_ids[pair.source], pair.frame
        if (camera_id, frame) in assigned:
            frame = next_frame[camera_id]
            next_frame[camera_id] += 1
            if frame > MAX_FRAME:
                raise ValueError(f"Hết số khung sáu chữ số cho cam_{camera_id:03d}.")
        assigned.add((camera_id, frame))
        stem = f"cam_{camera_id:03d}_{frame:06d}"
        plan.append((pair, pair.image.with_name(stem + ".jpg"), pair.label.with_name(stem + ".txt")))
    return plan, aliases


def move_file(source, target):
    if source == target:
        # On Windows, use an intermediate name for a case-only rename.
        temporary = source.with_name(f".rename-{uuid4().hex}{source.suffix}")
        source.rename(temporary)
        try:
            temporary.rename(target)
        except (OSError, KeyboardInterrupt):
            temporary.rename(source)
            raise
    else:
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"Tên đích đã tồn tại: {target}")
        source.rename(target)


def main():
    parser = argparse.ArgumentParser(description="Chuẩn hóa tên cặp JPG/TXT trong data/processed.")
    parser.add_argument("--apply", action="store_true", help="Thực hiện đổi tên. Mặc định chỉ xem trước.")
    args = parser.parse_args()

    try:
        plan, aliases = plan_names(read_pairs())
        changes = [
            (source, target)
            for pair, image, label in plan
            for source, target in ((pair.image, image), (pair.label, label))
            if source.name != target.name
        ]
        for source, target in changes:
            if source != target and (target.exists() or target.is_symlink()):
                raise FileExistsError(f"Tên đích đã tồn tại: {target}")

        print(f"{len(plan):,} cặp ảnh–nhãn, {len(changes):,} tệp cần đổi tên.")
        for source, camera_id in aliases.items():
            print(f"{source} -> cam_{camera_id:03d}")
        for source, target in changes[:12]:
            print(f"{source.relative_to(ROOT)} -> {target.name}")
        if not args.apply or not changes:
            return

        manifest = ROOT / "rename_manifest_3x6.csv"
        with manifest.open("x", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("source_group", "original_frame", "old_image", "new_image", "old_label", "new_label"))
            for pair, image, label in plan:
                paths = [path.relative_to(ROOT).as_posix() for path in (pair.image, image, pair.label, label)]
                writer.writerow((pair.source, pair.frame, *paths))

        completed = []
        try:
            for source, target in changes:
                move_file(source, target)
                completed.append((source, target))
        except (OSError, KeyboardInterrupt):
            for source, target in reversed(completed):
                move_file(target, source)
            raise
        print(f"Đã đổi tên {len(changes):,} tệp. Bảng đối chiếu: {manifest}")
    except (OSError, ValueError, KeyboardInterrupt) as error:
        parser.exit(1, f"Dừng đổi tên: {error}\n")


if __name__ == "__main__":
    main()
