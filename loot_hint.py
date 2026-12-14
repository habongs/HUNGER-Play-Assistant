"""Read-only, per-item hints for the hover outline and its text equivalent."""

from dataclasses import dataclass
import json

from planner import parse_tag


DEFAULT_PRICE = 1_000  # Catalog price per unit, in copper.
LEGEND = {"essential": "필수·보호", "quest": "퀘스트", "valuable": "고가", "neutral": "일반"}
COLORS = {
    "essential": "#53F291",
    "quest": "#FF6068",
    "valuable": "#53B4FF",
    "neutral": "#C0C9D1",
}


@dataclass(frozen=True)
class Hint:
    color: str
    title: str
    detail: str
    kind: str


def _quest_status(item, required, uncertain, refs, owned):
    """Keep a completed quest distinct from an unlinked quest item."""
    tracked = any(q["state"] == "tracking" for q, _ in refs)
    unparsed = any(parse_tag(tag) is None for tag in json.loads(item["quests"]))
    if unparsed or (not refs and item["category"] == "Quest"):
        return True, "퀘스트 연결 확인", None
    if not tracked:
        if not refs:
            return False, "퀘스트 연결 없음", None
        completed = all(q["state"] == "completed" for q, _ in refs)
        return False, "퀘스트 완료" if completed else "퀘스트 미추적", None
    if uncertain or not required:
        label = f"최소 {required}개 · 총량 미정" if required else "수량 미정"
        return True, f"퀘스트 {label}", None
    need = f"퀘스트 {required}개"
    if owned is None:
        return True, f"{need} · 재고 확인", None
    missing = max(0, required - owned)
    status = f"{missing}개 부족" if missing else "충족"
    return True, f"{need} · {status}", missing


def evaluate(store, item_id, high_price=DEFAULT_PRICE) -> Hint:
    """Use the saved totals, never the hovered stack or an estimated KB floor."""
    if type(high_price) is not int or high_price < 1:
        raise ValueError("고가 기준은 1동 이상의 정수로 입력하세요.")
    item = store.db.execute("SELECT * FROM items WHERE active=1 AND id=?", (item_id,)).fetchone()
    if item is None:
        raise ValueError("활성 아이템을 찾을 수 없습니다.")
    stash, bag = store.count(item_id, "stash"), store.count(item_id, "bag")
    owned = None if stash is None or bag is None else stash + bag
    quest, note, missing = _quest_status(item, *store.planner.quest_target(item_id), owned)

    # A personal override (including zero) controls the recommendation.
    # Show the tracked requirement separately even when it differs.
    pref = store.pref(item_id)
    target = pref["target"] if pref else None
    if target is not None:
        note += f" · 개인 목표 {target}개" if target else " · 목표 해제"
        missing = None if owned is None else max(0, target - owned)

    price = item["price"]
    if pref and pref["locked"]:
        kind, action = "essential", "개인 보호"
    elif missing:
        kind = "essential"
        action = f"목표 {missing}개 부족" if target is not None else "필수 획득"
    elif quest:
        kind, action = "quest", "퀘스트품"
    elif price is not None and price >= high_price:
        kind, action = "valuable", "고가 · 획득 추천"
    else:
        kind, action = "neutral", "일반"

    name = " ".join(item["ko"].split())
    if len(name) > 16:
        name = name[:15] + "…"
    cost = "미확인" if price is None else f"{price:,}동"
    stock = f"저장 수량  창고 {stash if stash is not None else '미등록'} · 가방 {bag if bag is not None else '미등록'}"
    return Hint(COLORS[kind], f"{name} · {action}", f"{stock} · 기준가 {cost}\n{note}", kind)
