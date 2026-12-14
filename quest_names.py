"""Local title suggestions. A localization token is not a quest ID or progress."""

from collections import defaultdict
import json
from pathlib import Path
import re
import struct

from locres import norm, split_bilingual


# Project KB §05. Require the original tag AND the named objective before
# considering an English title. Never infer a quest just from a shared item.
_KB = {
    "[메인] 루이 · 가르동의 승부수": ("Fresh Egg", "Gardon's Gambit"),
    "[메인] 스위트 씨 · 길쭉한 녀석": ("Longboy", "A Long Boy"),
    "[메인] 루이 · 아이 장난": ("Thick Branch", "Child's Play"),
    "[메인] 엘루아즈 · 최소한의 생필품": ("Damp Rag", "Bare Necessities"),
    "[메인] 피로 · 조직과 혈액": ("Dreg Head", "Tissue and Blood"),
}


def _compact(text):
    return norm(text).replace(" ", "")


def _title(key):
    return key.split("] ", 1)[-1].rsplit(" · ", 1)[-1]


def index_patch_titles(store, active, korean, bilingual, items):
    """Run inside Store.import_patch. Only paired variants introduce candidates."""
    previous = json.loads(store.get("quest_titles", "{}"))
    titles = {}
    item_names = {norm(i["en"]) for i in items}
    for (ns, key), (source, display) in active.items():
        if ns or not re.fullmatch("[0-9a-fA-F]{32}", key):
            continue
        token = f"{key}:{source}"
        old = previous.get(token)
        if korean is not None and bilingual is not None:
            h, text = bilingual.get((ns, key), (None, ""))
            if h != source or not (pair := split_bilingual(text)):
                continue
            ko, en = pair
            if korean.get((ns, key)) != (source, ko):
                continue
        elif old:
            ko, en = split_bilingual(display) or (display, old["en"])
            if norm(en) != norm(old["en"]):
                continue
        else:
            continue
        if (not re.search("[가-힣]", ko) or not re.search("[a-zA-Z]", en)
                or not (ko + en).isprintable() or max(len(ko), len(en)) > 100
                or norm(en) in item_names):
            continue
        aliases = [] if not old else [old["ko"], *old["aliases"]]
        titles[token] = dict(ko=ko, en=en, aliases=list(dict.fromkeys(a for a in aliases if a != ko))[:8])
    store.set("quest_titles", json.dumps(titles, ensure_ascii=False))


class QuestNames:
    """Read-only view of the planner's journal plus optional display aliases."""

    def __init__(self, store):
        self.journal = store.planner.journal()
        self.titles = json.loads(store.get("quest_titles", "{}"))
        self.manual = json.loads(store.get("quest_title_links", "{}"))
        self.links = {k: t for k, t in self.manual.items() if k in self.journal and t in self.titles}
        reserved = set(self.links.values())
        names = defaultdict(set)
        for token, t in self.titles.items():
            for label in (t["ko"], t["en"], *t["aliases"]):
                names[_compact(label)].add(token)
        candidates = {}
        owners = defaultdict(set)
        for key, q in self.journal.items():
            if key in self.links:
                continue
            options = names[_compact(_title(key))].copy()
            if key in _KB:
                item, title = _KB[key]
                if any(r["en"] == item for r in q["requirements"].values()):
                    options.update(names[_compact(title)])
            candidates[key] = options
            for token in options:
                owners[token].add(key)
        for key, options in candidates.items():
            if len(options) == 1:
                token = next(iter(options))
                if token not in reserved and len(owners[token]) == 1:
                    self.links[key] = token
        self.exact = defaultdict(set)
        self.search = {}
        for key, q in self.journal.items():
            labels = [_title(key)]
            if key in self.links:
                t = self.titles[self.links[key]]
                labels.extend((t["ko"], t["en"], *t["aliases"]))
            for label in labels:
                self.exact[_compact(label)].add(key)
            labels.append(key)
            for r in q["requirements"].values():
                labels.extend((r["ko"], r["en"], r["id"]))
            self.search[key] = [_compact(label) for label in labels]

    def label(self, key):
        if key not in self.links:
            return key
        t = self.titles[self.links[key]]
        return f"{key[:-len(_title(key))]}{t['ko']}  ({t['en']})"

    def filter(self, query):
        word = _compact(query)
        return {k for k, labels in self.search.items() if any(word in label for label in labels)}

    def match_lines(self, lines):
        """Match whole unique titles only. Never match an item name or a substring."""
        matches = set()
        for line in lines:
            keys = self.exact.get(_compact(line))
            if keys and len(keys) == 1:
                matches.update(keys)
        return matches

    def link(self, store, key, token):
        links = json.loads(store.get("quest_title_links", "{}"))
        if key not in store.planner.journal():
            raise ValueError("퀘스트 목록을 새로 고쳐 주세요.")
        if token is None:
            links.pop(key, None)
        else:
            if token not in json.loads(store.get("quest_titles", "{}")):
                raise ValueError("패치 목록을 새로 고쳐 주세요.")
            if any(t == token and k != key for k, t in links.items()):
                raise ValueError("다른 퀘스트에 직접 연결된 제목입니다. 기존 연결부터 해제하세요.")
            links[key] = token
        with store.db:
            store.set("quest_title_links", json.dumps(links, ensure_ascii=False))


def journal_lines(path, cancel):
    """One local PNG only. Crop the list for landscape journal screenshots."""
    from win_ocr import recognize

    path = Path(path).absolute()
    if path.drive.startswith("\\\\") or path.suffix.lower() != ".png" or not path.is_file():
        raise ValueError("로컬 일지 PNG를 선택하세요.")
    with path.open("rb") as f:
        header = f.read(24)
    if len(header) != 24 or header[:16] != b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR":
        raise ValueError("PNG 파일 형식이 올바르지 않습니다.")
    w, h = struct.unpack(">II", header[16:])
    region = None
    if w >= 960 and h >= 540 and 1.65 <= w / h <= 1.95:
        region = (round(w * .03), round(h * .15), round(w * .23), round(h * .75))
    return recognize(path=path, region=region, language="ko", cancel=cancel)
