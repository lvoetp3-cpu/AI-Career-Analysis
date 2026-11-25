"""步驟 5：網址代號化（契約 §10-12a）。送 LLM 前換成 [URL-n]，結果回來後由程式還原。"""
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

_URL = re.compile(
    r"(?:https?://|www\.)[^\s｜|，,；;）)\]]+"
    r"|\b[a-z0-9][a-z0-9\-]*(?:\.[a-z0-9\-]+)*\.(?:com|net|org|io|dev|me|app|tv|tw|co)(?:/[^\s｜|，,；;）)\]]*)?(?![A-Za-z0-9])"
)
_TOKEN = re.compile(r"\[URL-(\d+)\]")
_ELLIPSIS = ("…", "⋯", "...")
_PORTFOLIO_LABEL = re.compile(r"[^\[\]]{0,40}(?:作品集|作品(?:連結|網址|展示)|專案(?:連結|網址|展示))")


def _norm(u: str) -> str:
    u = u.strip().rstrip("…⋯.")
    u = re.sub(r"^https?://", "", u, flags=re.I)
    u = re.sub(r"^www\.", "", u, flags=re.I)
    return u.rstrip("/").lower()


@dataclass
class UrlEntry:
    display: str
    full: str | None
    truncated: bool


@dataclass
class UrlMap:
    entries: dict[int, UrlEntry] = field(default_factory=dict)

    def __len__(self):
        return len(self.entries)


def tokenize_urls(text: str, links: list[str]) -> tuple[str, UrlMap]:
    umap = UrlMap()
    n = 0

    def repl(m: re.Match) -> str:
        nonlocal n
        disp = m.group(0)
        truncated = disp.endswith(_ELLIPSIS)
        key = _norm(disp)
        full = next((l for l in links if _norm(l) == key), None)
        if full is None and truncated and key:
            matches = {l for l in links if _norm(l).startswith(key)}
            if len(matches) == 1:
                full = matches.pop()
        if full is None and not truncated and disp.lower().startswith(("https://", "http://")):
            full = disp
        n += 1
        umap.entries[n] = UrlEntry(disp, full, truncated and full is None)
        return f"[URL-{n}]"

    return _URL.sub(repl, text), umap


def _clean_str(s: str, umap: UrlMap, as_url: bool):
    """as_url：整個欄位應為網址。回傳字串或 None。"""
    m = _TOKEN.fullmatch(s.strip())
    if as_url and m:
        e = umap.entries.get(int(m.group(1)))
        return e.full if e and e.full else None
    return _TOKEN.sub(lambda mm: (umap.entries[int(mm.group(1))].display if int(mm.group(1)) in umap.entries else ""), s)


def preserve_portfolio(profile: dict, sections: Iterable[tuple[str, str]], umap: UrlMap) -> None:
    """Keep explicitly labeled portfolio links even when the model omits them."""
    candidates = {}
    for section, body in sections:
        if section not in {"作品集", "附件"}:
            continue
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        for index, line in enumerate(lines):
            for token in _TOKEN.finditer(line):
                label = line[:token.start()].strip(" ：:-") or line[token.end():].strip(" ：:-")
                if not label and index + 1 < len(lines):
                    label = lines[index + 1]
                title = label if _PORTFOLIO_LABEL.fullmatch(label) else None
                if section == "附件" and title is None:
                    continue
                entry = umap.entries.get(int(token[1]))
                if entry is None or (entry.full is None and not entry.truncated):
                    continue
                key = entry.full or entry.display
                if key not in candidates or (title and candidates[key][0] is None):
                    candidates[key] = (title, token[0])

    if not candidates:
        return
    portfolio = profile["portfolio"]
    used_ids = {item["id"] for item in portfolio}
    # Compare resolved destinations so repeated mentions of the same work stay one item.
    represented = set()
    for item in portfolio:
        for field in ("url", "source_text", "description", "title"):
            value = item.get(field)
            if not value:
                continue
            token = _TOKEN.search(value)
            if token and (entry := umap.entries.get(int(token[1]))):
                represented.add(entry.full or entry.display)
                break
            if field == "url":
                represented.add(value)
                break

    index = 1
    for key, (title, token) in candidates.items():
        if key in represented:
            continue
        matching = [item for item in portfolio if title and item["title"] == title and not item.get("url")]
        if len(matching) == 1:
            matching[0]["url"] = token
            continue
        while f"portfolio-{index}" in used_ids:
            index += 1
        portfolio.append({
            "id": f"portfolio-{index}",
            "title": title or "作品集",
            "url": token,
            "source_text": f"{title} {token}" if title else token,
        })
        index += 1


def restore_urls(profile: dict, umap: UrlMap) -> tuple[dict, list[str]]:
    notes: list[str] = []
    flags = profile.setdefault("missing_flags", [])

    def flag(path, msg):
        if not any(f["field_path"] == path and f["reason"] == "truncated" for f in flags):
            flags.append({"field_path": path, "reason": "truncated", "message": msg})

    def tok_of(item: dict):
        for k in ("url", "source_text", "description", "title"):
            v = item.get(k)
            if isinstance(v, str):
                m = _TOKEN.search(v)
                if m and int(m.group(1)) in umap.entries:
                    return umap.entries[int(m.group(1))]
        return None

    # portfolio / projects：url 欄位
    for sec in ("portfolio", "projects"):
        for i, item in enumerate(profile.get(sec, [])):
            if "url" not in item and sec == "projects":
                continue
            e = tok_of(item)
            cur = item.get("url")
            if isinstance(cur, str):
                cur = _clean_str(cur, umap, True) if _TOKEN.search(cur) else cur
            if not cur and e:
                cur = e.full
            item["url"] = cur
            if sec == "portfolio":
                trunc = bool(e and e.truncated and not cur)
                item["url_truncated"] = trunc
                if trunc:
                    flag(f"portfolio[{i}].url", "作品集網址在履歷上被截斷，請手動補上完整網址。")
                    notes.append("truncated_url_unresolved")
                elif e and cur and e.full:
                    notes.append("url_restored_from_link_annotations")
    # basics.links：url 必填，還原不了就移除該筆
    links = profile.get("basics", {}).get("links", [])
    if links:
        keep = []
        for it in links:
            u = it.get("url", "")
            u = _clean_str(u, umap, True) if _TOKEN.search(u) else u
            if u:
                it["url"] = u
                keep.append(it)
        profile["basics"]["links"] = keep

    # 其餘字串：殘留 [URL-n] 還原為顯示文字，對不上的清除
    def walk(o):
        if isinstance(o, dict):
            return {k: (walk(v) if not (k == "url" and isinstance(v, str)) else v) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(x) for x in o]
        if isinstance(o, str) and _TOKEN.search(o):
            return _clean_str(o, umap, False)
        return o

    profile = walk(profile)
    return profile, notes
