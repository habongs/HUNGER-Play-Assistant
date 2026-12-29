"""Build a disposable test workspace from a pinned local Git tree. Windows only."""
import argparse
import csv
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
PINS = {
    "4.8.9": "c8e3da34df4e411e7ec751721e352e7b6c57f5de",
    "4.8.11": "39e2465d955b9c11c0044127580deabbff769642",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="local Git repository with private inputs")
    parser.add_argument("version", help="release version label (e.g. 4.8.9, 4.8.11, 4.8.13)")
    parser.add_argument("mode", choices=["release", "replay", "repeat"])
    parser.add_argument("--commit", default=None, help="optional Git commit/ref override (defaults to pinned SHA or HEAD)")
    args = parser.parse_args()
    git_ref = args.commit or PINS.get(args.version, "HEAD")
    root = args.root.resolve(strict=True)
    if os.name != "nt" or not __debug__:
        raise SystemExit("Use Windows and Python without -O")
    if args.mode in ("replay", "repeat"):
        images = [p for p in sorted((root / "samples/hunger").glob("*/*"))
                  if p.name in ("frame.jpg", "frame.png")]
        with (HERE.parent / "inputs.csv").open(encoding="utf-8-sig") as f:
            expected = [row["sha256"] for row in csv.DictReader(f)]
        if [hashlib.sha256(p.read_bytes()).hexdigest() for p in images] != expected:
            raise SystemExit("Sample content or sort order changed")
    with tempfile.TemporaryDirectory(prefix="pa-test-") as tmp:
        base = Path(tmp)
        source = base / "src"
        for folder in ("env/Temp", "db", "rust"):
            (base / folder).mkdir(parents=True)
        archive = base / "source.zip"
        subprocess.run(["git", "-C", str(root), "-c", "core.autocrlf=true", "archive",
                        "--format=zip", "--output", str(archive), git_ref,
                        "VERSION", "native_engine", "games", "web_ui", "Database"], check=True)
        with zipfile.ZipFile(archive) as z:
            z.extractall(source)
        shutil.copyfile(HERE / "probe.tmpl", base / "probe.tmpl")
        env = os.environ.copy()
        env.setdefault("CARGO_HOME", str(Path.home() / ".cargo"))
        env.setdefault("RUSTUP_HOME", str(Path.home() / ".rustup"))
        env.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path(os.environ["LOCALAPPDATA"]) / "ms-playwright"))
        env.update(PA_TEST_SANDBOX=tmp, PROBE_ROOT=str(source), PROBE_DATA=str(base / "db/scratch"),
                   CARGO_TARGET_DIR=str(base / "target"), PYTHONUTF8="1")
        for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TMP", "TEMP"):
            env[key] = str(base / ("env/Temp" if key in ("TMP", "TEMP") else "env"))
        script = "release.py" if args.mode == "release" else "replay.py"
        env["PA_REPLAY_REPEAT"] = "1" if args.mode == "repeat" else "0"
        subprocess.run([sys.executable, "-B", str(HERE / script), str(root)],
                       env=env, cwd=base, check=True)


if __name__ == "__main__":
    main()
