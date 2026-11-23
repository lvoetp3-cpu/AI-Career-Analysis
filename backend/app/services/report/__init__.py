"""Project readable evidence labels without exposing the analysis snapshot."""

import re

_LABELS = {
    "basics": "履歷摘要",
    "work_experience": "工作經歷",
    "education": "學歷",
    "skills": "履歷技能",
    "projects": "專案",
    "certifications": "證照",
    "languages": "語言",
    "portfolio": "作品集",
    "autobiography": "自傳",
    "job_preferences": "履歷求職偏好",
}
_NAMED_FIELDS = {
    "work_experience": ("company", "title"),
    "education": ("school", "degree"),
    "skills": ("name",),
    "projects": ("title", "name"),
    "certifications": ("name",),
    "languages": ("language",),
    "portfolio": ("title",),
}
_ROOT = re.compile(r"^([a-z_]+)(?:\[([0-9]{1,6})\])?(?:\.|$)")
_RATING = re.compile(r"^career_input\.skill_ratings\[([0-9]{1,6})\](?:\.|$)")


def _item_name(items, index: int, fields: tuple[str, ...]) -> str | None:
    if not isinstance(items, list) or index >= len(items) or not isinstance(items[index], dict):
        return None
    for field in fields:
        value = items[index].get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _label(ref: dict, snapshot: dict) -> str:
    source, path = ref["source"], ref["path"]
    if source == "self_rating":
        match = _RATING.match(path)
        career = snapshot.get("career_input") or {}
        name = _item_name(career.get("skill_ratings"), int(match[1]), ("name",)) if match else None
        return f"技能自評：{name}" if name else "技能自評"
    if source == "preference":
        return "求職偏好"
    if source == "autobiography":
        return "自傳"
    match = _ROOT.match(path)
    if not match:
        return "履歷"
    section, index = match.groups()
    category = _LABELS.get(section, "履歷")
    name = _item_name(snapshot.get(section), int(index), _NAMED_FIELDS.get(section, ())) if index else None
    return f"{category}：{name}" if name else category


def evidence_labels(result: dict, snapshot: dict) -> dict[str, dict[str, str]]:
    labels = {}
    for direction in result.get("directions", []):
        for claim in direction.get("fit_evidence", []):
            for ref in claim.get("evidence_refs", []):
                labels.setdefault(ref["source"], {})[ref["path"]] = _label(ref, snapshot)
    return labels
