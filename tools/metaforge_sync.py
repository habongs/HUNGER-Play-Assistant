"""Standalone Low-Load MetaForge HUNGER Collector, Consensus Analyzer & Safe Local DB Refresher CLI (`v3.3.0`).

Usage:
    python tools/metaforge_sync.py                     # Polite sync (items, masteries, quests, maps, builds, loadouts) + consensus report
    python tools/metaforge_sync.py --sync-app-db       # Also safely refresh local hunger.sqlite3 (items/prices/drop rates; personal tables untouched)
    python tools/metaforge_sync.py --analyze-only      # 0 network requests; re-analyze local SQLite cache
    python tools/metaforge_sync.py --force             # Conditional ETag refresh + re-analyze
    python tools/metaforge_sync.py --interval 4.5      # Even gentler request spacing (seconds)

Outputs (local only, never committed to Git):
    %LOCALAPPDATA%\\HungerLocalAssistant\\metaforge\\metaforge_intel.sqlite3
    %LOCALAPPDATA%\\HungerLocalAssistant\\metaforge\\consensus_report.json
    %LOCALAPPDATA%\\HungerLocalAssistant\\metaforge\\consensus_report.md

Attribution: Data source: MetaForge (https://metaforge.app/hunger)
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.game_spec import get_active_game_spec
from core.metaforge_analyzer import analyze_metaforge_consensus
from core.metaforge_collector import (
    METAFORGE_ATTRIBUTION_TEXT,
    MetaForgeStore,
    PoliteFetchConfig,
    PoliteMetaForgeCollector,
    default_metaforge_db_path,
    default_metaforge_dir,
)
from core.metaforge_db_sync import sync_metaforge_to_local_assistant_db
from store import Store


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Polite low-load MetaForge HUNGER collector & high-reliability build consensus analyzer."
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=3.5,
        help="Minimum seconds between network requests (enforced floor: 3.0s; default: 3.5s)",
    )
    parser.add_argument(
        "--cache-ttl-hours",
        type=float,
        default=24.0,
        help="Local HTTP cache TTL in hours before making conditional requests (default: 24h)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Bypass local TTL and revalidate with conditional ETag/If-Modified-Since requests",
    )
    parser.add_argument(
        "--analyze-only",
        action="store_true",
        help="Make 0 network requests and re-run statistical consensus analysis on local SQLite cache",
    )
    parser.add_argument(
        "--no-loadout-details",
        action="store_true",
        help="Skip per-loadout detail equipment slot fetches (fewer requests)",
    )
    parser.add_argument(
        "--api-key",
        default="",
        help="Optional MetaForge X-API-Key (or set METAFORGE_API_KEY env var)",
    )
    parser.add_argument(
        "--db",
        default="",
        help="Optional custom path for metaforge_intel.sqlite3",
    )
    parser.add_argument(
        "--export-dir",
        default="",
        help="Optional directory for consensus_report.json and consensus_report.md",
    )
    parser.add_argument(
        "--sync-app-db",
        action="store_true",
        help="Safely refresh local hunger.sqlite3 master items/prices/container drop rates (never touches personal tables)",
    )
    parser.add_argument(
        "--app-db",
        default="",
        help="Optional custom path to local hunger.sqlite3 when --sync-app-db is enabled",
    )
    args = parser.parse_args(argv)

    # Hard lower bound >= 3.0s so automated scripts never stress MetaForge servers
    safe_interval = max(3.0, float(args.interval))
    db_path = Path(args.db) if args.db else default_metaforge_db_path()
    export_dir = Path(args.export_dir) if args.export_dir else default_metaforge_dir()

    print("========================================================================")
    print("  HUNGER MetaForge 저부하 데이터 수집 & 빌드 공통점 고신뢰 합의 분석기")
    print(f"  {METAFORGE_ATTRIBUTION_TEXT}")
    print("========================================================================")

    store = MetaForgeStore(db_path)
    try:
        if not args.analyze_only:
            cfg = PoliteFetchConfig(
                min_interval_sec=safe_interval,
                cache_ttl_hours=max(0.0, float(args.cache_ttl_hours)),
                fetch_loadout_details=not args.no_loadout_details,
                api_key=args.api_key,
                force_refresh=bool(args.force),
            )
            collector = PoliteMetaForgeCollector(
                store,
                config=cfg,
                progress_cb=lambda msg: print(f"[SYNC] {msg}"),
            )
            stats = collector.collect_all()
            if stats.warnings:
                for w in stats.warnings:
                    print(f"[WARN] {w}")
        else:
            print("[ANALYZE] --analyze-only 모드: 네트워크 요청 0회, 로컬 캐시만 분석합니다.")

        result = analyze_metaforge_consensus(store, export_dir=export_dir, save_snapshot=True)
        rep = result["report"]
        qs = rep["quality_summary"]
        print("\n=== 고신뢰 합의 분석 요약 (비전투 정책 준수) ===")
        print(
            f"  유효 표본: {qs['valid_builds_used']} / {qs['raw_build_candidates']}건 "
            f"(중복·도배 제거 {qs['dropped_duplicates']}건 · 유효 표본크기 n_eff={qs['effective_sample_size']})"
        )
        print(
            f"  평균 포인트: 비전투 {qs['avg_noncombat_points']}pt "
            f"(기교 {qs['avg_tree_points'].get('cunning', 0)} · "
            f"신체 {qs['avg_tree_points'].get('physiology', 0)} · "
            f"생존 {qs['avg_tree_points'].get('survival', 0)}) / "
            f"전투 {qs['avg_combat_points']}pt (추천 제외)"
        )
        print("\n  [전 빌드 공통 비전투 핵심 TOP 10 (Wilson 95% 신뢰 하한 순)]")
        for idx, n in enumerate(rep["universal_noncombat_core"][:10], 1):
            print(
                f"   {idx:2d}. [{n['confidence_grade']:6s}] {n['display_name']} "
                f"({n['tree_slug']} T{n['tier']}) — 채택 {n['adoption_pct']}% "
                f"(Wilson95 {n['wilson_low_95_pct']}%) · {n['invest_style']}"
            )

        qi = rep.get("quest_intel") or {}
        mi = rep.get("map_intel") or {}
        if qi.get("total_quests") or mi.get("maps_count"):
            print("\n=== 퀘스트 · 지도 비전투 인텔리전스 요약 ===")
            if qi.get("total_quests"):
                bk = qi.get("by_kind") or {}
                print(
                    f"  퀘스트 {qi['total_quests']}종 "
                    f"(스토리 {bk.get('story', 0)} · 일간 {bk.get('daily', 0)} · "
                    f"주간 {bk.get('weekly', 0)} · 월간 {bk.get('monthly', 0)}) · "
                    f"필수품 {qi.get('needed_items_unique', 0)}종 · 컨테이너 드롭률 {qi.get('container_drop_sources', 0)}종"
                )
            if mi.get("maps_count"):
                print(
                    f"  탐험 지도 {mi['maps_count']}종 · 던전 {mi['dungeons_count']}종 · "
                    f"비전투 마커 총 {mi['noncombat_pins_total']:,}핀 (몬스터/보스 전투 마커 제외)"
                )
                for mp in mi.get("maps") or []:
                    print(
                        f"    - {mp['label_ko']}: 랜드마크 {mp['landmarks_count']} · "
                        f"탈출구 {mp['extraction_points']} · 잠금문 {mp['locked_doors']} · "
                        f"퀘스트 지점 {mp['quest_pin_count']} · 채집 {mp['gathering_nodes']} · 상자 {mp['loot_containers']}"
                    )

        if args.sync_app_db:
            spec = get_active_game_spec()
            if args.app_db:
                app_db_path = Path(args.app_db)
            else:
                app_dir = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / spec.storage_dir_name
                app_dir.mkdir(parents=True, exist_ok=True)
                app_db_path = app_dir / spec.db_filename
            app_store = Store(app_db_path)
            try:
                sync_res = sync_metaforge_to_local_assistant_db(store, app_store)
                print("\n=== 로컬 플레이 어시스턴트 DB 최신화 (비파괴 · 개인 데이터 보존) ===")
                print(f"  대상 DB : {app_db_path}")
                print(f"  결과    : {sync_res['message']}")
            finally:
                app_store.db.close()

        print(f"\n[OK] SQLite 캐시 DB : {db_path}")
        print(f"[OK] JSON 합의 데이터: {export_dir / 'consensus_report.json'}")
        print(f"[OK] Markdown 리포트 : {export_dir / 'consensus_report.md'}")
        return 0
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
