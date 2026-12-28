"""Recompute the paired counts from the redacted logs. Python 3.9+, no dependencies."""
import argparse
import csv
import io
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSIONS = ("4.8.9", "4.8.11")
SIZES = (1920, 2560)
FRAMES = range(71)
args = argparse.ArgumentParser(description=__doc__)
args.add_argument("--write", action="store_true", help="regenerate grid.csv and offsets.csv")
options = args.parse_args()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def emit(name, rows):
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    target = ROOT / name
    if options.write:
        target.write_bytes(out.getvalue().encode("utf-8"))
    check(target.read_text(encoding="utf-8-sig") == out.getvalue(), name + " out of sync")


def parse(version):
    text = (ROOT / f"replay-{version}.txt").read_text(encoding="utf-8-sig")
    cells = {}
    offsets = {}
    for line in text.splitlines():
        fields = line.split()
        if line.startswith("grid "):
            _, index, width, kind, found, accepted, scroll = fields
            key = int(index), int(width)
            check(key not in cells, f"duplicate grid {key}")
            n, a, s = map(int, (found, accepted, scroll))
            check(0 <= a + s <= n and min(a, s) >= 0, f"bad counts {key}")
            cells[key] = (kind, n, a, s, n - a - s)
        if line.startswith("vertical_offset_px "):
            dy, n, returned, a = map(int, fields[1::2])
            check(dy not in offsets and 0 <= a <= returned <= n == 20, "bad offset")
            offsets[dy] = (n, returned, a)
    check(set(cells) == {(i, w) for i in FRAMES for w in SIZES}, "incomplete replay")
    check(sorted(offsets) == list(range(-3, 6)), "incomplete Y sweep")
    check(cells[70, 2560][2] == offsets[0][2] + 1, "expected 1 bag match")
    check(text.count("starter_icon_templates.json 2105106 ") == 2, "icon source missing")
    check(len(re.findall(r"(?m)^games/.* True$", text)) == 4, "starter asset mismatch")
    check("exit 0" in text, "replay failed")
    return cells, offsets


(old, y_old), (new, y_new) = map(parse, VERSIONS)
columns = ("screen", "occupied", "accepted", "scroll", "unresolved")
rows = [["frame", "width", "height"] + [f"{v}_{c}" for v in VERSIONS for c in columns]]
for i, w in sorted(old):
    rows.append([i, w, w * 9 // 16, *old[i, w], *new[i, w]])
emit("grid.csv", rows)
yrows = [["dy_from_detected_top_px"] + [f"{v}_{c}" for v in VERSIONS
                                       for c in ("wide", "returned", "accepted")]]
for dy in sorted(y_old):
    yrows.append([dy, *y_old[dy], *y_new[dy]])
emit("offsets.csv", yrows)


def split_stash(g):
    return {i for i in FRAMES if all(g[i, w][0] == "stash_split" for w in SIZES)}


common = split_stash(old) & split_stash(new)
for v, g in zip(VERSIONS, (old, new)):
    group = split_stash(g)
    print(v, "split stash both sizes", len(group), "fewer accepted at QHD",
          sum(g[i, 2560][2] < g[i, 1920][2] for i in group))
    print(v, "frame 70 QHD", g[70, 2560])
print("common split stash", len(common), "dropped", sorted(split_stash(old) - common))
for w in SIZES:
    for v, g in zip(VERSIONS, (old, new)):
        print(v, w, "occupied / accepted / scroll / unresolved",
              [sum(g[i, w][k] for i in common) for k in range(1, 5)])
    for k in (2, 4):
        delta = {i: new[i, w][k] - old[i, w][k] for i in common}
        print(w, columns[k], "up / equal / down", sum(x > 0 for x in delta.values()),
              sum(x == 0 for x in delta.values()), sum(x < 0 for x in delta.values()))
        print("changes", sorted((i, x) for i, x in delta.items() if x))
print("screen changes", [(i, w, old[i, w][0], new[i, w][0])
                         for i, w in sorted(old) if old[i, w][0] != new[i, w][0]])
print("verified", len(rows) - 1, "paired rows and", len(yrows) - 1, "offsets")


def table(name):
    with (ROOT / name).open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


inputs = table("inputs.csv")
check([int(t["frame"]) for t in inputs] == list(FRAMES), "input order")
locker = table("locker-cells.csv")
check(len(locker) == 192, "locker rows")
for version, group in zip(VERSIONS, (old, new)):
    records = [r for r in locker if r["version"] == version]
    wide = [r for r in records if r["width"] == "2560" and r["wide"] == "true"]
    check(len(wide) == 44, "wide count")
    print(version, "QHD wide accepted", sum(t["accepted"] == "true" for t in wide), "/", len(wide))
    for sample in [66, 67, 69, 70]:
        for width in SIZES:
            cells = [r for r in records if int(r["frame"]) == sample and int(r["width"]) == width]
            check(len(cells) == group[sample, width][1], "locker occupancy mismatch")
            check(sum(t["accepted"] == "true" for t in cells) == group[sample, width][2],
                  "locker acceptance mismatch")
    release = (ROOT / f"release-{version}.txt").read_text(encoding="utf-8-sig")
    plans = [s for s in release.splitlines() if s.startswith("dry-run ")]
    check(len(plans) == 8 and all(s.endswith("untouched True") for s in plans), "dry run")
    check(release.count("ui level ") == 3 and "ui duplicate " in release, "profession UI")
    if version == "4.8.11":
        for line in plans:
            valid = line.startswith(("dry-run clean ", "dry-run mixed ", "dry-run 한글 설치 폴더 "))
            expected = "0 True  ['INSTALL_MANIFEST.json', 'PlayAssistant.exe', 'Uninstall_PlayAssistant.exe']"
            check(expected in line if valid else "2 False " in line and " [] " in line, line)
        check("ui duplicate 0 warning True" in release, "duplicate warning")

probe = table("x-probe-4.8.11.csv")
check(len(probe) == 220, "X probes")
for dx in range(-2, 3):
    trial = [q for q in probe if int(q["dx"]) == dx]
    check(len(trial) == 44, "incomplete X probe")
    print("QHD dx", dx, "accepted", sum(q["accepted"] == "true" for q in trial))
    if dx == 0:
        def signature(q):
            return tuple(q[k] for k in ("frame", "row", "col", "candidate", "accepted"))
        check(sorted(map(signature, trial)) == sorted(map(signature, wide)), "X baseline")
print("verified locker cells, X probes and release checks")
