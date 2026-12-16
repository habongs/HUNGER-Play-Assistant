"""Standalone CLI for Mode A (F10 hotkey) & Mode B (Steam F12 / folder watch) sample collection."""

from __future__ import annotations

import argparse
from pathlib import Path
import time

from core.game_spec import get_active_game_spec
from core.sample_collector import (
    FolderWatchSampleCollector,
    WindowsHotkeySampleCollector,
    default_samples_dir,
    detect_screenshot_dirs,
    import_folder_screenshots,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect real-game UI samples locally (Mode A F10 / Mode B Folder).")
    parser.add_argument("--hotkey", default="", help="Mode A: register one-shot hotkey (F9, F10, F11, BACKSLASH)")
    parser.add_argument("--watch", default="", help="Mode B: watch a Steam F12 / Win+PrtScr folder (zero capture APIs)")
    parser.add_argument("--import-once", default="", help="Mode B: import existing screenshots from a folder and exit")
    parser.add_argument("--tag", default="auto", help="Sample tag (auto, stash, bag, container, tooltip, journal, tracker, mastery, qhd)")
    parser.add_argument("--out", default="", help="Optional output samples directory")
    parser.add_argument("--list-dirs", action="store_true", help="Print auto-detected Steam/Windows screenshot folders")
    args = parser.parse_args()

    spec = get_active_game_spec()
    samples_dir = Path(args.out) if args.out else default_samples_dir(spec)

    if args.list_dirs:
        dirs = detect_screenshot_dirs(spec)
        if not dirs:
            print("자동 감지된 스크린샷 폴더가 없습니다.")
        for d in dirs:
            print(f"- {d['label']}: {d['path']}")
        return

    if args.import_once:
        res = import_folder_screenshots(args.import_once, samples_dir=samples_dir, spec=spec, tag=args.tag)
        print(f"가져오기 완료: 신규 {res['imported_count']}건, 중복 건너뜀 {res['skipped_duplicates']}건 -> {samples_dir}")
        return

    hotkey_col = None
    watch_col = None
    if args.hotkey:
        hotkey_col = WindowsHotkeySampleCollector(
            samples_dir,
            spec=spec,
            on_saved=lambda m: print(f"[Mode A {args.hotkey}] 저장됨: {m.sample_id} ({m.resolution}, dpi={m.dpi}, cursor={m.cursor_client})"),
        )
        st = hotkey_col.start(hotkey=args.hotkey, tag=args.tag)
        print(f"[Mode A] {st['hotkey']} 대기 시작 (게임 창 활성 시에만 1회 캡처) -> {samples_dir}")

    if args.watch:
        watch_col = FolderWatchSampleCollector(
            samples_dir,
            spec=spec,
            on_saved=lambda m: print(f"[Mode B Folder] 자동 수집됨: {m['sample_id']} ({m['resolution']})"),
        )
        watch_col.start(watch_dir=args.watch, tag=args.tag)
        print(f"[Mode B] 폴더 감시 시작 (캡처 API 미사용): {args.watch} -> {samples_dir}")

    if hotkey_col is None and watch_col is None:
        parser.print_help()
        return

    print("종료하려면 Ctrl+C를 누르세요.")
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        if hotkey_col:
            hotkey_col.stop()
        if watch_col:
            watch_col.stop()


if __name__ == "__main__":
    main()
