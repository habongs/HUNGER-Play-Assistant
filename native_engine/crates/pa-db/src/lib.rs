#![recursion_limit = "256"]

pub mod ai_copilot;
pub mod cosmetics_prof;
pub mod game_pack;
pub mod locres_native;
pub mod logistics_extra;
pub mod metaforge_native;
pub mod recommend;
pub mod store;
pub mod winhttp_client;

pub use game_pack::{
    discover_game_packs, get_embedded_asset, load_launcher_config, locate_workspace_root,
    normalize_ui_language, register_embedded_assets, save_launcher_config, CurrencySpec,
    CurrencyTextSpan, CurrencyTierSpec, GameDataBundle, GameSpec, LauncherConfig, PackRulesSpec,
    TraderDefSpec, TraderRepRankSpec, TraderSystemSpec, UiThemeSpec, DEFAULT_PORT,
    LEGACY_DEFAULT_PORT,
};
pub use recommend::{
    evaluate_full_bag_swap, evaluate_full_bag_swap_lang, evaluate_item, evaluate_item_with_trust,
    evaluate_live_bag_swap_lang, format_compact_hover_card, localize_hover_verdict,
    localize_tier_badge, strip_redundant_quest_prefixes, CompactHoverCardSpec, CompactHoverTone,
    EvalInput, EvaluationMode, FullBagSwapVerdict, ItemEvaluation, LiveBagContext,
    LiveBagSlotInput, LiveSafePocketObservation, QuestNeedDetail, StockConfidence,
    StockTrustContext,
};
pub use store::{
    build_item_decision_json, build_item_decision_json_lang, check_cached_tile_validation,
    invalidate_cached_tile_validation, is_valid_raster_image_bytes, normalize_lookup_key,
    parse_expected_profile_id, parse_nullable_qty_field, record_cached_tile_validation,
    release_build_id, split_bilingual_smart_rust, ApiMutationError, CatalogItem, DeclaredMapDef,
    MapLandmarkDef, MapReferenceBeacon, NativeStore, PlayerMapPos, ProfessionObs,
    ProfessionSaveOutcome, StitchedMirrorCell, StitchedMirrorGrid, TeachTemplateOutcome,
    TempWaypoint, UnknownPatchCacheEntry, UserProfile, ENGINE_VERSION, FEEDBACK_DISCORD,
    FEEDBACK_EMAIL, ROOT_VERSION,
};
pub use winhttp_client::winhttp_get_bytes;
