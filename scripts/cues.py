#!/usr/bin/env python3
"""Export an editable shot sheet and a temporary SRT marker track. Python 3.8+."""
import argparse
import csv
from fractions import Fraction
from pathlib import Path
import re

CATALOG = Path(__file__).resolve().parents[1] / "references" / "shots.md"
PRESETS = {
    "15": "01@1,06@2,07@1,10@2,11@2.5,17@2.5,20@2,22@2",
    "24": "11@2,06@2,07@1,04@1,08@2,09@2,12@3,13@1,15@2,17@3,18@1,20@2,22@2",
}


def load_catalog():
    shots, full = {}, []
    previous = Fraction(0)
    for line in CATALOG.read_text(encoding="utf-8").splitlines():
        if not re.match(r"^\|[0-9]{2}\|", line):
            continue
        key, span, title, frame, motion, sound = (p.strip() for p in line.strip("|").split("|"))
        start, end = map(Fraction, span.split("–"))
        if start != previous or end <= start or key in shots:
            raise ValueError(f"分镜表的时间或编号异常，检查 {key}")
        shots[key] = (title, frame, motion, sound)
        full.append((key, end-start))
        previous = end
    if previous != 40 or len(shots) != 22:
        raise ValueError("分镜表需要包含 22 个连续动作段，共 40 秒")
    return shots, full


def parse_sequence(raw, shots):
    sequence = []
    for item in raw.replace("，", ",").split(","):
        key, _, value = item.strip().partition("@")
        key = key.strip().zfill(2)
        if key not in shots or not value.strip():
            raise ValueError(f"无效片段 {item!r}，示例 06@2.5")
        seconds = Fraction(value.strip())
        if seconds <= 0:
            raise ValueError("时长必须大于零")
        sequence.append((key, seconds))
    return sequence


def nearest(number):
    return int(number + Fraction(1, 2))


def timestamp(frame, fps):
    ms = nearest(1000*frame/fps)
    minutes, ms = divmod(ms, 60000)
    hours, minutes = divmod(minutes, 60)
    seconds, ms = divmod(ms, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def export(out, fps, sequence, shots):
    if not 1 <= fps <= 240:
        raise ValueError("帧率须在 1 到 240 之间，可填 30000/1001")
    cursor, start = Fraction(0), 0
    markers, rows = [], []
    for i, (key, seconds) in enumerate(sequence, start=1):
        cursor += seconds
        end = nearest(cursor*fps)
        if end <= start:
            raise ValueError(f"第 {i} 段取整后不足一帧，请增加时长")
        a, b = timestamp(start, fps), timestamp(end, fps)
        title, visual, motion, sound = shots[key]
        rows.append((i, key, title, a, b, start, end, end-start, str(fps),
                     visual, motion, sound, "", ""))
        markers.append(f"{i}\n{a} --> {b}\n{i:02d}  {title}\n{sound}\n")
        start = end
    out.mkdir(parents=True, exist_ok=False)
    with (out / "shots.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["顺序","手法编号","手法","起点","终点","起帧","止帧（不含）","帧数",
                         "帧率","构图与字位","动作与切点","声音落点","实际片内字","素材文件"])
        writer.writerows(rows)
    (out / "markers.srt").write_text("\n".join(markers), encoding="utf-8")
    print(f"{len(rows)} 段，共 {start} 帧，结束于 {timestamp(start, fps)}，输出至 {out}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--preset", choices=["15","24","40"], default="40", help="片长，默认 40 秒")
    group.add_argument("--sequence", help="按编号和秒数重组，如 01@1,06@2,22@2")
    parser.add_argument("--fps", default="30", help="帧率，支持整数、小数和分数")
    parser.add_argument("--out", type=Path, required=True, help="新输出目录")
    args = parser.parse_args()
    try:
        shots, full = load_catalog()
        raw = args.sequence if args.sequence is not None else PRESETS.get(args.preset)
        sequence = full if raw is None else parse_sequence(raw, shots)
        export(args.out, Fraction(args.fps), sequence, shots)
    except FileExistsError:
        parser.error("输出目录已存在，请指定新目录，保留之前的文件")
    except (OSError, ValueError, ZeroDivisionError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
