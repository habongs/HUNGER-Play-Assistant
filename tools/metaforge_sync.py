"""Standalone Low-Load MetaForge HUNGER Collector & Consensus Analyzer CLI (`v3.2.0`).

Usage:
    python tools/metaforge_sync.py                     # Polite sync (24h cache, >=3.5s gap) + consensus report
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
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.metaforge_analyzer import analyze_metaforge_consensus
from core.metaforge_collector import (
    METAFORGE_ATTRIBUTION_TEXT,
    MetaForgeStore,
    PoliteFetchConfig,
    PoliteMetaForgeCollector,
    default_metaforge_db_path,
    default_metaforge_dir,
)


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

        print(f"\n[OK] SQLite 캐시 DB : {db_path}")
        print(f"[OK] JSON 합의 데이터: {export_dir / 'consensus_report.json'}")
        print(f"[OK] Markdown 리포트 : {export_dir / 'consensus_report.md'}")
        return 0
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
