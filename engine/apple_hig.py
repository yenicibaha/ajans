#!/usr/bin/env python3
"""
AJANS Apple Human Interface Guidelines Official JSON Reader & Cache (apple_hig.py)
Reads Apple's HIG strictly from official DocC JSON endpoints (NEVER HTML scraping):
  1. Fetches TOC index:
       https://developer.apple.com/tutorials/data/design/human-interface-guidelines.json
  2. Opens relevant HIG topic pages via:
       https://developer.apple.com/tutorials/data/design/human-interface-guidelines/<SAYFA>.json
     Default mandatory pages: layout, typography, color, tab-bars, lists-and-tables, sf-symbols, materials
  3. Extracts concrete headings, rules, and citations into a compact digest injected into UI Designer (Maya)
     & Frontend (Faye) prompts, with exact source citations beside every rule!
"""

import os
import sys
import json
import urllib.request
from datetime import datetime, timezone

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
HIG_CACHE_DIR = os.path.join(PROJECT_ROOT, "collaboration", "hig_cache")
HIG_BASE = "https://developer.apple.com/tutorials/data/design/human-interface-guidelines"

REQUIRED_HIG_PAGES = (
    "layout",
    "typography",
    "color",
    "tab-bars",
    "lists-and-tables",
    "sf-symbols",
    "materials",
)


def utc_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _fetch_json(url, timeout=12):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "AJANS-Studio-Designer/1.0",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _flatten_inline(inline_list):
    """Extract clean plain text from Apple DocC inlineContent arrays."""
    parts = []
    for node in inline_list or []:
        if not isinstance(node, dict):
            continue
        ntype = node.get("type")
        if ntype == "text":
            parts.append(node.get("text", ""))
        elif ntype == "codeVoice":
            parts.append(f"`{node.get('code', '')}`")
        elif ntype == "reference":
            ident = str(node.get("identifier", ""))
            slug = ident.split("/")[-1].replace("-", " ").strip()
            if node.get("overridingTitle"):
                slug = node["overridingTitle"]
            parts.append(slug)
        elif ntype in ("strong", "emphasis") and isinstance(node.get("inlineContent"), list):
            parts.append(_flatten_inline(node["inlineContent"]))
        elif "inlineContent" in node:
            parts.append(_flatten_inline(node["inlineContent"]))
    return " ".join("".join(parts).split())


def _extract_content_blocks(blocks, out_headings, out_rules):
    for blk in blocks or []:
        if not isinstance(blk, dict):
            continue
        btype = blk.get("type")
        if btype == "heading":
            txt = (blk.get("text") or "").strip()
            if txt and len(out_headings) < 12:
                out_headings.append(txt)
        elif btype == "paragraph":
            txt = _flatten_inline(blk.get("inlineContent", []))
            if txt and len(txt) > 18 and len(out_rules) < 16:
                out_rules.append(txt[:260])
        elif btype in ("unorderedList", "orderedList"):
            for item in blk.get("items", []):
                _extract_content_blocks(item.get("content", []), out_headings, out_rules)
        elif btype == "row":
            for col in blk.get("columns", []):
                _extract_content_blocks(col.get("content", []), out_headings, out_rules)
        elif btype == "aside":
            _extract_content_blocks(blk.get("content", []), out_headings, out_rules)


def parse_hig_page_json(slug, data):
    meta = data.get("metadata", {}) or {}
    title = meta.get("title") or slug.replace("-", " ").title()
    abstract = _flatten_inline(data.get("abstract", []))
    headings, rules = [], []
    for sec in data.get("primaryContentSections", []):
        _extract_content_blocks(sec.get("content", []), headings, rules)

    # Also extract subpage slugs referenced inside this document
    sub_slugs = sorted({
        k.split("/")[-1]
        for k in (data.get("references") or {})
        if "human-interface-guidelines/" in k.lower()
    })

    return {
        "slug": slug,
        "title": title,
        "sourceUrl": f"{HIG_BASE}.json" if slug == "index" else f"{HIG_BASE}/{slug}.json",
        "abstract": abstract[:320],
        "headings": headings[:10],
        "keyRules": rules[:12],
        "linkedSlugs": sub_slugs[:20],
        "fetchedAt": utc_iso(),
    }


def fetch_and_cache_hig(pages=None, force_refresh=False):
    """Fetch root TOC + all requested Apple HIG JSON pages and save clean digests."""
    os.makedirs(HIG_CACHE_DIR, exist_ok=True)
    target_pages = list(pages or REQUIRED_HIG_PAGES)
    digest_path = os.path.join(HIG_CACHE_DIR, "hig_digest.json")

    if not force_refresh and os.path.exists(digest_path):
        try:
            with open(digest_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if all(p in cached.get("pages", {}) for p in target_pages):
                return cached
        except Exception:
            pass

    result = {
        "indexUrl": f"{HIG_BASE}.json",
        "fetchedAt": utc_iso(),
        "availableTopics": [],
        "pages": {},
    }

    # Step 1: Read root human-interface-guidelines.json TOC
    try:
        root_json = _fetch_json(f"{HIG_BASE}.json")
        root_parsed = parse_hig_page_json("index", root_json)
        result["rootAbstract"] = root_parsed["abstract"]
        result["availableTopics"] = root_parsed["linkedSlugs"]
        with open(os.path.join(HIG_CACHE_DIR, "human-interface-guidelines.json"), "w", encoding="utf-8") as rf:
            json.dump(root_json, rf, indent=2, ensure_ascii=False)
    except Exception as e:
        result["rootError"] = str(e)

    # Step 2: Open each required SAYFA.json
    for slug in target_pages:
        clean_slug = slug.strip().lower().replace(".json", "")
        url = f"{HIG_BASE}/{clean_slug}.json"
        raw_cache = os.path.join(HIG_CACHE_DIR, f"{clean_slug}.json")
        page_json = None
        try:
            page_json = _fetch_json(url)
            with open(raw_cache, "w", encoding="utf-8") as pf:
                json.dump(page_json, pf, indent=2, ensure_ascii=False)
        except Exception:
            if os.path.exists(raw_cache):
                try:
                    with open(raw_cache, "r", encoding="utf-8") as pf:
                        page_json = json.load(pf)
                except Exception:
                    page_json = None

        if page_json:
            result["pages"][clean_slug] = parse_hig_page_json(clean_slug, page_json)

    with open(digest_path, "w", encoding="utf-8") as df:
        json.dump(result, df, indent=2, ensure_ascii=False)
    return result


def build_designer_hig_prompt_block(pages=None):
    """Build a concise cited Apple HIG JSON block for UI/UX Designer (Maya) & Frontend (Faye)."""
    digest = fetch_and_cache_hig(pages=pages, force_refresh=False)
    lines = [
        "=== APPLE HUMAN INTERFACE GUIDELINES (LIVE OFFICIAL JSON SPEC) ===",
        f"Index JSON: {digest.get('indexUrl')}",
        f"Available Topic Slugs: {', '.join(digest.get('availableTopics', [])[:18])}",
        "",
        "MANDATORY DESIGN & CITATION RULES:",
        "- Read/reference ONLY official Apple HIG JSON endpoints (`https://developer.apple.com/tutorials/data/design/human-interface-guidelines/<page>.json`).",
        "- ICONS: Use SF Symbols (`CupertinoIcons` / native SF Symbols on iOS/Flutter; crisp SF-style SVGs on web) [source: `sf-symbols.json`].",
        "- COLORS: Use Apple System Colors / semantic adaptive light+dark colors (`CupertinoColors.systemBackground`, `secondarySystemBackground`, `label`, `secondaryLabel`, `systemGreen`/`tintColor`, contrast-checked) [source: `color.json`].",
        "- TYPOGRAPHY: Use Apple System Font (`.SF Pro Text` / `.SF Pro Display` / default Flutter Cupertino system font matching iOS Dynamic Type scale — NO arbitrary decorative web fonts) [source: `typography.json`].",
        "- LAYOUT & COMPONENTS: Follow Safe Areas, margins, 44x44pt minimum tap targets [source: `layout.json`], translucent/Liquid Glass materials (`BackdropFilter` / ultraThinMaterial) [source: `materials.json`], clean tab bars [source: `tab-bars.json`], and inset-grouped lists/rows [source: `lists-and-tables.json`].",
        "- CITATION MANDATE: Next to EVERY design decision in specs, comments, and reports, explicitly write `[HIG: <page>.json]` (e.g., `[HIG: color.json]`, `[HIG: sf-symbols.json]`, `[HIG: typography.json]`).",
        "",
        "EXTRACTED OFFICIAL APPLE HIG JSON RULES BY PAGE:",
    ]

    for slug, info in digest.get("pages", {}).items():
        lines.append(f"• **{info.get('title')}** (`{info.get('sourceUrl')}`)")
        if info.get("abstract"):
            lines.append(f"  Summary: {info['abstract']}")
        for rule in info.get("keyRules", [])[:3]:
            lines.append(f"  - {rule} [HIG: {slug}.json]")

    return "\n".join(lines)


if __name__ == "__main__":
    act = sys.argv[1] if len(sys.argv) > 1 else "fetch"
    if act == "digest":
        print(build_designer_hig_prompt_block())
    else:
        extra = sys.argv[2:] if len(sys.argv) > 2 else None
        res = fetch_and_cache_hig(pages=extra, force_refresh=(act == "refresh"))
        print(json.dumps({
            "ok": True,
            "indexUrl": res["indexUrl"],
            "pagesFetched": list(res["pages"].keys()),
            "cacheDir": HIG_CACHE_DIR,
        }, indent=2))
