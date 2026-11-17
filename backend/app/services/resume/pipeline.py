"""解析流程總入口（純函式；不碰資料庫與儲存，由路由層負責）。"""
from dataclasses import dataclass, field

from .errors import ParseError
from .namemask import mask_names, parse_variants
from .parser import LLMClient, prune_dangling, schema_errors, structure_resume
from .pdf_text import extract
from .redact import redact
from .urlmask import UrlMap, restore_urls, tokenize_urls


@dataclass
class ParseOutcome:
    ok: bool
    profile: dict | None = None
    error_code: str | None = None
    user_message: str | None = None
    notes: list[str] = field(default_factory=list)
    attempts: int = 0


def prepare_text(text: str, links: list[str], name_raw: str | None) -> tuple[str, UrlMap, dict[str, int]]:
    """遮蔽順序：規則式個資（含 Email、社群網址）→ 其餘網址代號化 → 姓名。"""
    safe, counts = redact(text)
    safe, umap = tokenize_urls(safe, links)
    safe, n = mask_names(safe, parse_variants(name_raw))
    if len(umap):
        counts["urls_tokenized"] = len(umap)
    if n:
        counts["name_masked"] = n
    return safe, umap, counts


def run_parse(pdf_bytes: bytes, llm: LLMClient, name_variants: str | None = None) -> ParseOutcome:
    try:
        ex = extract(pdf_bytes)
        safe, umap, counts = prepare_text(ex.text, ex.links, name_variants)
        profile, attempts, n0 = structure_resume(safe, llm)
        profile, n1 = restore_urls(profile, umap)
        n2 = prune_dangling(profile)
        if schema_errors(profile):  # 還原後仍須合 Schema
            raise ParseError("SCHEMA_INVALID")
        notes = ["unicode_selective_normalized", "pii_redacted_before_llm:" + ",".join(f"{k}={v}" for k, v in sorted(counts.items()))]
        if not name_variants:
            notes.append("name_masking_skipped_rule_based_only")
        notes += n0 + n1 + n2
        profile["parse_notes"] = notes
        return ParseOutcome(ok=True, profile=profile, notes=notes, attempts=attempts)
    except ParseError as e:
        return ParseOutcome(ok=False, error_code=e.code, user_message=e.user_message)
