"""
Career Page Normalization & Category Filtering.

Supports both legacy plain-string URLs ("https://boards.greenhouse.io/stripe")
and categorized objects ({"url": "...", "category": "FinTech", "label": "Stripe"}).
"""
from __future__ import annotations

from typing import Any


DEFAULT_CAREER_CATEGORY = "General"


def normalize_career_pages(raw: list[Any] | None) -> list[dict[str, Any]]:
    """Normalize mixed str/dict career page entries into {url, category, label} dicts."""
    if not raw:
        return []
    seen: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for entry in raw:
        if isinstance(entry, str):
            for part in entry.split(","):
                url = part.strip()
                if url and url not in seen:
                    seen.add(url)
                    normalized.append({
                        "url": url,
                        "category": DEFAULT_CAREER_CATEGORY,
                        "label": None,
                    })
        elif isinstance(entry, dict):
            url = str(entry.get("url") or "").strip()
            if url and url not in seen:
                seen.add(url)
                cat = str(entry.get("category") or DEFAULT_CAREER_CATEGORY).strip() or DEFAULT_CAREER_CATEGORY
                label = str(entry.get("label")).strip() if entry.get("label") else None
                normalized.append({
                    "url": url,
                    "category": cat,
                    "label": label,
                })
    return normalized


def extract_career_page_urls(raw: list[Any] | None, category: str | None = None) -> list[str]:
    """Return URLs from normalized career pages, optionally filtered by category."""
    pages = normalize_career_pages(raw)
    if category and category.strip().lower() not in {"all", ""}:
        target = category.strip().lower()
        return [p["url"] for p in pages if p["category"].lower() == target]
    return [p["url"] for p in pages]


def list_career_categories(raw: list[Any] | None) -> list[str]:
    """Return sorted unique categories present in the user's career pages."""
    cats = {p["category"] for p in normalize_career_pages(raw)}
    return sorted(cats)
