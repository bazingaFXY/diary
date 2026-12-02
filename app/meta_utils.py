from __future__ import annotations

import re

MOODS = [
    ("happy", "开心"),
    ("calm", "平静"),
    ("sad", "难过"),
    ("angry", "生气"),
    ("anxious", "焦虑"),
    ("tired", "疲惫"),
    ("thoughtful", "沉思"),
    ("excited", "兴奋"),
]

MOOD_KEYS = {k for k, _ in MOODS}
MOOD_LABELS = {k: lab for k, lab in MOODS}
MOOD_LABEL_TO_KEY = {lab.lower(): k for k, lab in MOODS}
MOOD_ORDER = {k: i for i, (k, _) in enumerate(MOODS)}


def _split_parts(raw: str | list[str] | None) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        parts = raw
    else:
        parts = re.split(r"[,，]+", str(raw))
    return [str(p).strip() for p in parts if str(p).strip()]


def _canon_mood_token(token: str) -> str:
    """Builtin moods -> key; custom moods -> trimmed label (max 32)."""
    t = token.strip()
    if not t:
        return ""
    low = t.lower()
    if low in MOOD_KEYS:
        return low
    if low in MOOD_LABEL_TO_KEY:
        return MOOD_LABEL_TO_KEY[low]
    return t[:32]


def moods_list(raw: str | None) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for part in _split_parts(raw):
        token = _canon_mood_token(part)
        if not token:
            continue
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(token)
    out.sort(key=lambda k: (0, MOOD_ORDER[k]) if k in MOOD_ORDER else (1, k.lower()))
    return out


def normalize_moods(raw: str | list[str] | None) -> str | None:
    """Normalize to comma-separated mood tokens (builtin keys + custom labels)."""
    if raw is None:
        return None
    tokens = moods_list(",".join(_split_parts(raw)))
    return ",".join(tokens) if tokens else None


def normalize_mood(value: str | list[str] | None) -> str | None:
    return normalize_moods(value)


def mood_label(token: str) -> str:
    return MOOD_LABELS.get(token, token)


def moods_match(stored: str | None, needle: str) -> bool:
    want = _canon_mood_token(needle)
    if not want:
        return True
    return want.lower() in {t.lower() for t in moods_list(stored)}


def normalize_tags(raw: str | list[str] | None) -> str:
    if raw is None:
        return ""
    if isinstance(raw, list):
        parts = raw
    else:
        parts = re.split(r"[,，\s]+", str(raw))
    seen: dict[str, str] = {}
    for p in parts:
        tag = p.strip()
        if not tag:
            continue
        if len(tag) > 32:
            tag = tag[:32]
        key = tag.lower()
        if key not in seen:
            seen[key] = tag
    return ",".join(seen.values())


def tags_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [t for t in raw.split(",") if t]


def tags_match(stored: str, needle: str) -> bool:
    want = needle.strip().lower()
    if not want:
        return True
    return any(want == t.lower() or want in t.lower() for t in tags_list(stored))
