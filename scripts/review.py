#!/usr/bin/env python3
"""Create a small inspection pack for a local short film. Requires ffmpeg, ffprobe and Pillow >= 10.1."""
import argparse
import bisect
import json
import math
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    raise SystemExit("Pillow >= 10.1 required. Use an existing media environment or install Pillow.")


def run(*cmd):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p.returncode:
        raise ValueError(p.stderr[-1300:] or f"{cmd[0]} failed")
    return p


def probe(filename, *args):
    return json.loads(run("ffprobe", "-v", "error", *args, "-of", "json", filename).stdout)


def layout(samples, frames, out, cols, headline, width=360):
    with Image.open(next(iter(frames.values()))) as im:
        w, h = width, round(im.height*width/im.width)
    margin, banner, foot = 14, 52, 36
    rows = math.ceil(len(samples) / cols)
    sheet = Image.new("RGB", (margin + cols*(w+margin), banner + rows*(h+foot)), "#181b20")
    pen = ImageDraw.Draw(sheet)
    font, title = ImageFont.load_default(size=16), ImageFont.load_default(size=21)
    pen.text((margin, 13), headline, font=title, fill="#f2f4f8")
    for j, (n, seconds, tag) in enumerate(samples):
        x = margin + (j % cols)*(w+margin)
        y = banner + (j // cols)*(h+foot)
        with Image.open(frames[n]) as im:
            tile = im if im.size == (w,h) else im.resize((w,h), Image.Resampling.LANCZOS)
            sheet.paste(tile, (x,y))
        color = "#ffc951" if tag == "AT" else "#bbc9d8"
        if tag == "AT":
            pen.rectangle((x-2,y-2,x+w+1,y+h+1), outline=color, width=2)
        pen.text((x,y+h+5), f"{seconds:07.3f}s    f{n:04d}    {tag}",font=font,fill=color)
    sheet.save(out, quality=93, subsampling=0)


def inspect(path, target, cuts):
    if not path.is_file():
        raise ValueError("Provide an existing local video file")
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError("Choose a new or empty output directory to avoid replacing a review")
    for tool in ("ffprobe", "ffmpeg"):
        if not shutil.which(tool):
            raise ValueError(f"{tool} missing from PATH")
    path = str(path.resolve())
    entries = "stream=codec_name,width,height,avg_frame_rate,duration,start_time"
    video = probe(path, "-select_streams", "V:0", "-show_entries", entries)["streams"]
    if not video:
        raise ValueError("No video track")
    audio = probe(path, "-select_streams", "a:0", "-show_entries", entries)["streams"]
    raw = probe(path, "-select_streams", "V:0", "-show_entries", "frame=best_effort_timestamp_time")["frames"]
    if not raw or any("best_effort_timestamp_time" not in frame for frame in raw):
        raise ValueError("Cannot get reliable presentation timestamps")
    times = [float(f["best_effort_timestamp_time"]) for f in raw]
    times = [round(t-times[0], 6) for t in times]
    if any(b<a for a,b in zip(times,times[1:])):
        raise ValueError("Unordered presentation timestamps")
    last = len(times)-1
    def at(t):
        return min(last, bisect.bisect_left(times, t - 0.0005))
    def sample(n, tag=""):
        return n, times[n], tag
    indices = sorted({at(times[-1]*j/11) for j in range(12)} | {0, last})
    overview = [sample(n) for n in indices]
    strips = []
    for t in sorted(set(cuts)):
        if not 0 < t <= times[-1]+0.0005 or at(t) == 0:
            raise ValueError(f"Cut {t}s outside usable range after first frame through {times[-1]}s")
        n = at(t)
        strips += [sample(at(times[n]-.2), "LEAD"), sample(n-1, "PREV"),
                   sample(n, "AT"), sample(at(times[n]+.2), "TAIL")]
    selected = sorted(set(n for n, _, _ in overview+strips))
    report = {"video":video[0], "frame_count":len(times), "audio":audio[0] if audio else None,
              "overview_frames":indices, "cut_frames":[{"index":n,"seconds":t} for n,t,label in strips if label=="AT"]}
    with tempfile.TemporaryDirectory() as tmp:
        expr = "+".join(f"eq(n\\,{n})" for n in selected)
        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-xerror", "-i", path, "-map", "0:V:0",
               "-vf", f"select='{expr}',scale=720:-2,setsar=1", "-fps_mode", "passthrough",
               "-q:v","2",str(Path(tmp)/"%05d.jpg")]
        if audio:
            cmd += ["-map", "0:a:0", "-af", "volumedetect", "-f", "null", "-"]
        log = run(*cmd).stderr
        if audio:
            levels = re.findall(r"(mean_volume|max_volume):\s*(-?\d+(?:\.\d+)?) dB",log)
            report["audio_dbfs"] = {k:float(v) for k,v in levels}
        files = sorted(Path(tmp).glob("*.jpg"))
        if len(files) != len(selected):
            raise ValueError("Frame extraction count mismatch. Check the input by decoding it.")
        frames = dict(zip(selected, files))
        target.mkdir(parents=True,exist_ok=True)
        layout(overview, frames, target/"overview.jpg",4,"FRAME REVIEW   /   360 px     +     first to last")
        if strips:
            layout(strips, frames, target/"cuts.jpg",4,"CUT REVIEW   /   lead, previous frame, cut, tail")
            pairs = [s for s in strips if s[2] in ("PREV","AT")]
            layout(pairs, frames, target/"pairs.jpg",2,"MATCH CUT   /   last frame out, first frame in",720)
        (target/"review.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
        print(json.dumps(report,ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("film",type=Path)
    parser.add_argument("--out",type=Path,required=True,help="new or empty directory")
    parser.add_argument("--cuts",nargs="+",type=float,default=[],help="seconds relative to first displayed frame")
    args = parser.parse_args()
    try:
        inspect(args.film,args.out,args.cuts)
    except (ValueError, OSError, TypeError) as error:
        parser.error(str(error))
