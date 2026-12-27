#!/usr/bin/env python3
"""Generate Booyaka Instrument SVG README kits and social preview cards.

Stdlib-only Python 3.11+. Reads a declarative JSON spec (.github/readme-spec.json)
and renders theme-aware light/dark SVGs with pure-CSS @keyframes motion gated by
prefers-reduced-motion:

  - banner-{light,dark}.svg      960x216  Hero banner with animated schematic & ledger
  - pipeline-{light,dark}.svg    960x148  Animated architecture flow diagram
  - metrics-{light,dark}.svg     960x172  Animated hairline telemetry bar chart
  - demo-{light,dark}.svg        960x228  Animated vector terminal replay
  - btn-{i}-{light,dark}.svg     188x34   Tactile flat-corner action buttons
  - divider-{light,dark}.svg     960x10   Hairline rule with terracotta tick
  - social-preview.svg          1280x640  OpenGraph social preview card (Matte Carbon)

Pass --live --repo owner/name to refresh release tags and PyPI/npm weekly downloads.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import textwrap
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

SEMVER_TAG_STR = r"v?\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?"
SEMVER_TAG_RE = re.compile(rf"^{SEMVER_TAG_STR}$")
LEADING_TAG_RE = re.compile(rf"^({SEMVER_TAG_STR})(?=$|\s)")
RELEASE_BUTTON_RE = re.compile(rf"^(RELEASE\s+)({SEMVER_TAG_STR})(\s+.*)?$", re.IGNORECASE)
RELEASE_ALT_RE = re.compile(rf"^(\s*release\s+)({SEMVER_TAG_STR})(\s*)$", re.IGNORECASE)
RELEASE_METRIC_LABELS = frozenset({"VERSION", "RELEASE"})
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
PICTURE_BLOCK_RE = re.compile(r"<picture\b[^>]*>.*?</picture>", re.IGNORECASE | re.DOTALL)
P_BLOCK_RE = re.compile(r"<p\b[^>]*>.*?</p>", re.IGNORECASE | re.DOTALL)
ANCHOR_BLOCK_RE = re.compile(r"<a\b(?P<attrs>[^>]*)>(?P<body>.*?)</a>", re.IGNORECASE | re.DOTALL)
IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE | re.DOTALL)
HREF_ATTR_RE = re.compile(r"""(\bhref\s*=\s*)(["'])(.*?)\2""", re.IGNORECASE | re.DOTALL)
ALT_ATTR_RE = re.compile(r"""(\balt\s*=\s*)(["'])(.*?)\2""", re.IGNORECASE | re.DOTALL)

THEMES: dict[str, dict[str, str]] = {
    "light": {
        "bg": "#f6f5f0",
        "surface": "#ffffff",
        "subtle": "#eeece5",
        "border": "#dfddd4",
        "border_strong": "#c8c5b9",
        "ink": "#161614",
        "ink2": "#5c5a54",
        "ink3": "#838077",
        "accent": "#c24d2c",
        "accent_soft": "#f7e6e0",
        "on_accent": "#ffffff",
        "forest": "#1f6f4a",
        "steel": "#2a5d8a",
    },
    "dark": {
        "bg": "#111110",
        "surface": "#181816",
        "subtle": "#22221f",
        "border": "#2c2b27",
        "border_strong": "#3d3b35",
        "ink": "#efede8",
        "ink2": "#9a968c",
        "ink3": "#6e6b63",
        "accent": "#e06c47",
        "accent_soft": "#2e1d17",
        "on_accent": "#111110",
        "forest": "#4eb882",
        "steel": "#6aa6d8",
    },
}

FONT_UI = '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif'
FONT_MONO = 'ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace'


def _fmt_count(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 10_000:
        return f"{n / 1_000:.1f}k"
    return f"{n:,}"


def _http_json(url: str, headers: dict[str, str] | None = None) -> dict | None:
    req_headers = {"User-Agent": "booyaka101-readme-kit/1.0", "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None


def _format_tag_like(old_tag: str, new_tag: str) -> str:
    if old_tag.startswith("V") and new_tag.startswith("v"):
        return "V" + new_tag[1:]
    return new_tag


def _update_meta_right(meta_right: str, latest_tag: str) -> str | None:
    parts = [p.strip() for p in meta_right.split("·")]
    if not parts:
        return None
    m = LEADING_TAG_RE.match(parts[0])
    if not m:
        return None
    tail = parts[0][m.end():]
    parts[0] = f"{_format_tag_like(m.group(1), latest_tag)}{tail}"
    updated = " · ".join(parts)
    return updated if updated != meta_right else None


def _update_button_label(label: str, latest_tag: str) -> str | None:
    m = RELEASE_BUTTON_RE.match(label)
    if not m:
        return None
    updated = f"{m.group(1)}{_format_tag_like(m.group(2), latest_tag)}{m.group(3) or ''}"
    return updated if updated != label else None


def _update_metric_release_value(label: str, value: str, latest_tag: str) -> str | None:
    if label.strip().upper() not in RELEASE_METRIC_LABELS:
        return None
    m = LEADING_TAG_RE.match(value)
    if not m:
        return None
    updated = f"{_format_tag_like(m.group(1), latest_tag)}{value[m.end():]}"
    return updated if updated != value else None


def _collect_spec_release_updates(spec: dict, latest_tag: str) -> dict[tuple[str | int, ...], str]:
    tel = spec.get("telemetry") or {}
    if not tel.get("github_release") or not SEMVER_TAG_RE.fullmatch(latest_tag):
        return {}
    updates: dict[tuple[str | int, ...], str] = {}
    meta_right = spec.get("meta_right")
    if isinstance(meta_right, str):
        new_meta = _update_meta_right(meta_right, latest_tag)
        if new_meta is not None:
            updates[("meta_right",)] = new_meta
    for idx, btn in enumerate(spec.get("buttons", [])):
        label = btn.get("label") if isinstance(btn, dict) else None
        if isinstance(label, str):
            new_label = _update_button_label(label, latest_tag)
            if new_label is not None:
                updates[("buttons", idx, "label")] = new_label
    for idx, metric in enumerate(spec.get("metrics", [])):
        if (
            isinstance(metric, list)
            and len(metric) >= 2
            and isinstance(metric[0], str)
            and isinstance(metric[1], str)
        ):
            new_val = _update_metric_release_value(metric[0], metric[1], latest_tag)
            if new_val is not None:
                updates[("metrics", idx, 1)] = new_val
    return updates


def _replace_json_strings(text: str, updates: dict[tuple[str | int, ...], str]) -> str:
    if not updates:
        return text
    decoder = json.JSONDecoder()
    replacements: list[tuple[int, int, str]] = []

    def _skip_ws(pos: int) -> int:
        while pos < len(text) and text[pos] in " \t\r\n":
            pos += 1
        return pos

    def _walk(pos: int, path: tuple[str | int, ...]) -> int:
        pos = _skip_ws(pos)
        ch = text[pos]
        if ch == "{":
            pos = _skip_ws(pos + 1)
            if text[pos] == "}":
                return pos + 1
            while True:
                pos = _skip_ws(pos)
                key, pos = decoder.raw_decode(text, pos)
                pos = _skip_ws(pos) + 1
                pos = _walk(pos, path + (key,))
                pos = _skip_ws(pos)
                if text[pos] == "}":
                    return pos + 1
                pos += 1
        if ch == "[":
            pos = _skip_ws(pos + 1)
            if text[pos] == "]":
                return pos + 1
            idx = 0
            while True:
                pos = _walk(pos, path + (idx,))
                idx += 1
                pos = _skip_ws(pos)
                if text[pos] == "]":
                    return pos + 1
                pos += 1
        if ch == '"':
            old_val, end = decoder.raw_decode(text, pos)
            if path in updates:
                new_val = updates[path]
                if new_val != old_val:
                    raw_slice = text[pos:end]
                    encoded = json.dumps(new_val, ensure_ascii=("\\u" in raw_slice))
                    replacements.append((pos, end, encoded))
            return end
        _, end = decoder.raw_decode(text, pos)
        return end

    _walk(0, ())
    for start, end, encoded in sorted(replacements, reverse=True):
        text = text[:start] + encoded + text[end:]
    return text


def sync_readme_spec_text(text: str, latest_tag: str) -> str:
    """Update only release-tag fields in raw readme-spec.json text, preserving formatting."""
    if not SEMVER_TAG_RE.fullmatch(latest_tag):
        return text
    spec = json.loads(text)
    updates = _collect_spec_release_updates(spec, latest_tag)
    return _replace_json_strings(text, updates)


def _leading_html_p_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    pos = 0
    length = len(text)
    while pos < length:
        while pos < length and text[pos].isspace():
            pos += 1
        if pos >= length:
            break
        comment = HTML_COMMENT_RE.match(text, pos)
        if comment:
            pos = comment.end()
            continue
        pic = PICTURE_BLOCK_RE.match(text, pos)
        if pic:
            pos = pic.end()
            continue
        p_match = P_BLOCK_RE.match(text, pos)
        if p_match:
            spans.append((p_match.start(), p_match.end()))
            pos = p_match.end()
            continue
        break
    return spans


def _normalize_assets_dir(assets_dir: str) -> str:
    normalized = Path(assets_dir).as_posix().rstrip("/")
    return re.sub(r"^(?:\./)+", "", normalized)


def sync_readme_header_release(
    readme_text: str,
    repo: str | None,
    latest_tag: str,
    assets_dir: str = ".github/assets",
) -> str:
    """Update release href/alt only inside a Booyaka README header button block."""
    if not repo or "/" not in repo or not SEMVER_TAG_RE.fullmatch(latest_tag):
        return readme_text
    owner, repo_name = repo.split("/", 1)
    if owner.lower() != "booyaka101":
        return readme_text

    assets_prefix = _normalize_assets_dir(assets_dir)
    btn_asset_re = re.compile(rf"{re.escape(assets_prefix)}/btn-\d+-(?:light|dark)\.svg", re.IGNORECASE)
    release_href_re = re.compile(
        rf"^https://github\.com/{re.escape(owner)}/{re.escape(repo_name)}/releases/(?:tag/(?P<tag>{SEMVER_TAG_STR})|latest)$",
        re.IGNORECASE,
    )

    def _replace_img_alt(img_match: re.Match[str]) -> str:
        img_tag = img_match.group(0)

        def _replace_alt(alt_match: re.Match[str]) -> str:
            prefix, quote, value = alt_match.group(1), alt_match.group(2), alt_match.group(3)
            m = RELEASE_ALT_RE.match(value)
            if not m:
                return alt_match.group(0)
            new_val = f"{m.group(1)}{_format_tag_like(m.group(2), latest_tag)}{m.group(3)}"
            return f"{prefix}{quote}{new_val}{quote}"

        return ALT_ATTR_RE.sub(_replace_alt, img_tag)

    def _replace_anchor(anchor_match: re.Match[str]) -> str:
        attrs = anchor_match.group("attrs")
        body = anchor_match.group("body")
        href_match = HREF_ATTR_RE.search(attrs)
        if not href_match:
            return anchor_match.group(0)
        url_match = release_href_re.match(href_match.group(3))
        if not url_match:
            return anchor_match.group(0)

        new_attrs = attrs
        old_tag = url_match.group("tag")
        if old_tag is not None:
            new_url = href_match.group(3)[: url_match.start("tag")] + latest_tag
            new_attrs = (
                attrs[: href_match.start(3)]
                + new_url
                + attrs[href_match.end(3) :]
            )
        new_body = IMG_TAG_RE.sub(_replace_img_alt, body)
        return f"<a{new_attrs}>{new_body}</a>"

    out = readme_text
    for start, end in reversed(_leading_html_p_spans(readme_text)):
        block = out[start:end]
        if not btn_asset_re.search(block):
            continue
        new_block = ANCHOR_BLOCK_RE.sub(_replace_anchor, block)
        if new_block != block:
            out = out[:start] + new_block + out[end:]
    return out


def _apply_live_telemetry_with_tag(spec: dict, repo: str | None) -> tuple[dict, str | None]:
    tel = spec.get("telemetry") or {}
    if not tel:
        return spec, None

    updated = json.loads(json.dumps(spec))
    latest_tag: str | None = None

    if tel.get("github_release") and repo:
        headers = {}
        token = os.environ.get("GITHUB_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = _http_json(f"https://api.github.com/repos/{repo}/releases/latest", headers)
        if isinstance(data, dict) and data.get("tag_name"):
            candidate = str(data["tag_name"])
            if SEMVER_TAG_RE.fullmatch(candidate):
                latest_tag = candidate
                for path, new_val in _collect_spec_release_updates(updated, latest_tag).items():
                    if path == ("meta_right",):
                        updated["meta_right"] = new_val
                    elif len(path) == 3 and path[0] == "buttons":
                        updated["buttons"][int(path[1])]["label"] = new_val
                    elif len(path) == 3 and path[0] == "metrics":
                        updated["metrics"][int(path[1])][1] = new_val

    weekly: int | None = None
    if tel.get("pypi"):
        pkg = urllib.parse.quote(str(tel["pypi"]), safe="")
        data = _http_json(f"https://pypistats.org/api/packages/{pkg}/recent")
        if isinstance(data, dict) and isinstance(data.get("data"), dict):
            lw = data["data"].get("last_week")
            if isinstance(lw, int) and lw >= 0:
                weekly = lw
    elif tel.get("npm"):
        pkg = urllib.parse.quote(str(tel["npm"]), safe="@")
        data = _http_json(f"https://api.npmjs.org/downloads/point/last-week/{pkg}")
        if isinstance(data, dict) and isinstance(data.get("downloads"), int):
            weekly = data["downloads"]

    if weekly is not None and weekly > 0:
        metric_idx = tel.get("downloads_metric_index")
        if isinstance(metric_idx, int) and 0 <= metric_idx < len(updated.get("metrics", [])):
            updated["metrics"][metric_idx][1] = f"{_fmt_count(weekly)} / wk"

    return updated, latest_tag


def apply_live_telemetry(spec: dict, repo: str | None) -> dict:
    """Refresh release tag and package downloads in memory; keep static values on error."""
    updated, _ = _apply_live_telemetry_with_tag(spec, repo)
    return updated


def _reduced_motion_css(selectors: str) -> str:
    return (
        f"@media (prefers-reduced-motion: reduce) {{ "
        f"{selectors} {{ animation: none !important; opacity: 1 !important; transform: none !important; }} "
        f"}}"
    )


def _schematic_audio(t: dict[str, str], animated: bool = True) -> tuple[str, str]:
    bars = [
        10, 18, 28, 14, 24, 34, 20, 12, 26, 36, 18, 10, 22, 32, 26, 14,
        28, 20, 12, 30, 38, 22, 14, 24, 18, 10, 26, 20, 14, 8,
    ]
    wave = []
    for i, h in enumerate(bars):
        x = 12 + i * 7.8
        y = 66 - h / 2
        color = t["accent"] if 12 <= i <= 18 else t["ink2"] if i < 12 else t["border_strong"]
        wave.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="3.2" height="{h}" rx="1" fill="{color}"/>'
        )
    text_blocks = [
        (12, 20, 48, t["border_strong"], ""),
        (66, 20, 32, t["border_strong"], ""),
        (104, 20, 56, t["accent_soft"], "seg-active"),
        (166, 20, 42, t["border_strong"], ""),
        (214, 20, 30, t["border_strong"], ""),
    ]
    rects = []
    for x, y, w, fill, cls in text_blocks:
        stroke_attr = f' stroke="{t["accent"]}" stroke-width="1"' if cls else ""
        cls_attr = f' class="{cls}"' if cls else ""
        rects.append(f'<rect x="{x}" y="{y}" width="{w}" height="10" rx="2" fill="{fill}"{stroke_attr}{cls_attr}/>')
    anchors = [16, 104, 160, 214]
    links = [
        f'<line x1="{ax}" y1="32" x2="{ax}" y2="46" stroke="{t["accent"] if i == 1 else t["border_strong"]}" '
        f'stroke-width="1" stroke-dasharray="2,2"/>'
        f'<circle cx="{ax}" cy="31" r="2" fill="{t["accent"] if i == 1 else t["ink3"]}"/>'
        for i, ax in enumerate(anchors)
    ]
    css = ""
    if animated:
        css = """
        .playhead { animation: playhead-sweep 6s ease-in-out infinite; }
        .seg-active { animation: seg-pulse 3s ease-in-out infinite; }
        @keyframes playhead-sweep {
          0%, 100% { transform: translateX(0px); }
          50% { transform: translateX(56px); }
        }
        @keyframes seg-pulse {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.65; }
        }
        """
    body = f"""
    <rect x="0" y="0" width="260" height="104" rx="4" fill="{t['surface']}" stroke="{t['border']}" stroke-width="1"/>
    <text x="12" y="13" font-family='{FONT_MONO}' font-size="8" fill="{t['ink3']}" letter-spacing="0.8">TEXT / EPUB 3</text>
    {''.join(rects)}
    {''.join(links)}
    <line x1="12" y1="66" x2="248" y2="66" stroke="{t['border']}" stroke-width="1"/>
    {''.join(wave)}
    <g class="playhead">
      <line x1="104" y1="43" x2="104" y2="85" stroke="{t['accent']}" stroke-width="1.5"/>
      <rect x="101.5" y="40" width="5" height="4" rx="0.5" fill="{t['accent']}"/>
    </g>
    <text x="12" y="97" font-family='{FONT_MONO}' font-size="8" fill="{t['ink3']}" letter-spacing="0.8">AUDIO / SMIL PAR</text>
    <text x="248" y="97" text-anchor="end" font-family='{FONT_MONO}' font-size="8" fill="{t['accent']}">00:42.18</text>
    """
    return body, css


def _schematic_cad(t: dict[str, str], animated: bool = True) -> tuple[str, str]:
    css = ""
    if animated:
        css = """
        .kerf-path { animation: kerf-trace 4.5s linear infinite; }
        .anchor-dot { animation: anchor-pulse 2.2s ease-in-out infinite; }
        @keyframes kerf-trace {
          to { stroke-dashoffset: -56; }
        }
        @keyframes anchor-pulse {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.45; }
        }
        """
    body = f"""
    <rect x="0" y="0" width="260" height="104" rx="4" fill="{t['surface']}" stroke="{t['border']}" stroke-width="1"/>
    <line x1="0" y1="26" x2="260" y2="26" stroke="{t['border']}" stroke-width="0.6" stroke-dasharray="3,4"/>
    <line x1="0" y1="52" x2="260" y2="52" stroke="{t['border']}" stroke-width="0.6" stroke-dasharray="3,4"/>
    <line x1="0" y1="78" x2="260" y2="78" stroke="{t['border']}" stroke-width="0.6" stroke-dasharray="3,4"/>
    <line x1="65" y1="0" x2="65" y2="104" stroke="{t['border']}" stroke-width="0.6" stroke-dasharray="3,4"/>
    <line x1="130" y1="0" x2="130" y2="104" stroke="{t['border']}" stroke-width="0.6" stroke-dasharray="3,4"/>
    <line x1="195" y1="0" x2="195" y2="104" stroke="{t['border']}" stroke-width="0.6" stroke-dasharray="3,4"/>
    <path class="kerf-path" d="M 48 64 C 48 26, 98 18, 130 34 C 162 18, 212 26, 212 64 C 212 88, 170 92, 130 82 C 90 92, 48 88, 48 64 Z"
          fill="{t['accent_soft']}" stroke="{t['accent']}" stroke-width="1.25" stroke-dasharray="4,3"/>
    <path d="M 60 62 C 60 34, 100 28, 130 42 C 160 28, 200 34, 200 62 C 200 80, 166 83, 130 74 C 94 83, 60 80, 60 62 Z"
          fill="none" stroke="{t['ink']}" stroke-width="1.5"/>
    <circle cx="130" cy="57" r="10" fill="none" stroke="{t['ink2']}" stroke-width="1.2"/>
    <line x1="60" y1="36" x2="60" y2="62" stroke="{t['accent']}" stroke-width="1"/>
    <rect x="57.5" y="33.5" width="5" height="5" fill="{t['surface']}" stroke="{t['accent']}" stroke-width="1.2"/>
    <circle class="anchor-dot" cx="60" cy="62" r="2.8" fill="{t['accent']}"/>
    <circle cx="130" cy="42" r="2.5" fill="{t['ink']}"/>
    <circle cx="200" cy="62" r="2.5" fill="{t['ink']}"/>
    <text x="10" y="15" font-family='{FONT_MONO}' font-size="8" fill="{t['ink3']}" letter-spacing="0.8">MM / AC1024</text>
    <text x="250" y="96" text-anchor="end" font-family='{FONT_MONO}' font-size="8" fill="{t['accent']}">+KERF 0.15mm</text>
    """
    return body, css


def _schematic_cli(t: dict[str, str], animated: bool = True, cli_cmd: str | None = None) -> tuple[str, str]:
    cmd = (cli_cmd or 'grokscope ask "bun vs node"').strip()
    if len(cmd) > 30:
        cmd = cmd[:27].rstrip() + "..."
    caret_x = min(238.0, 24.0 + len(cmd) * 5.5 + 4.0)
    css = ""
    if animated:
        css = """
        .caret { animation: caret-blink 1.1s steps(1, end) infinite; }
        .cite-a { animation: cite-pulse 3.2s ease-in-out infinite; }
        .cite-b { animation: cite-pulse 3.2s ease-in-out 0.6s infinite; }
        @keyframes caret-blink { 50% { opacity: 0; } }
        @keyframes cite-pulse {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.45; }
        }
        """
    body = f"""
    <rect x="0" y="0" width="260" height="104" rx="4" fill="{t['surface']}" stroke="{t['border']}" stroke-width="1"/>
    <line x1="0" y1="20" x2="260" y2="20" stroke="{t['border']}" stroke-width="1"/>
    <rect x="10" y="7" width="6" height="6" rx="1" fill="{t['accent']}"/>
    <rect x="20" y="7" width="6" height="6" rx="1" fill="{t['border_strong']}"/>
    <rect x="30" y="7" width="6" height="6" rx="1" fill="{t['border_strong']}"/>
    <text x="250" y="13" text-anchor="end" font-family='{FONT_MONO}' font-size="7.5" fill="{t['ink3']}">TTY / OSC-8</text>
    <text x="12" y="38" font-family='{FONT_MONO}' font-size="9.5" fill="{t['accent']}" font-weight="700">$</text>
    <text x="24" y="38" font-family='{FONT_MONO}' font-size="9" fill="{t['ink']}">{escape(cmd)}</text>
    <rect class="caret" x="{caret_x:.1f}" y="30" width="5" height="10" fill="{t['accent']}"/>
    <rect x="12" y="49" width="142" height="5" rx="1.5" fill="{t['border_strong']}"/>
    <rect class="cite-a" x="160" y="48" width="20" height="7" rx="1.5" fill="{t['accent_soft']}" stroke="{t['accent']}" stroke-width="0.8"/>
    <rect x="12" y="60" width="174" height="5" rx="1.5" fill="{t['border_strong']}"/>
    <rect class="cite-b" x="192" y="59" width="20" height="7" rx="1.5" fill="{t['accent_soft']}" stroke="{t['accent']}" stroke-width="0.8"/>
    <rect x="12" y="71" width="112" height="5" rx="1.5" fill="{t['border']}"/>
    <line x1="12" y1="84" x2="248" y2="84" stroke="{t['border']}" stroke-width="1"/>
    <rect x="12" y="90" width="5" height="6" fill="{t['forest']}"/>
    <text x="22" y="96" font-family='{FONT_MONO}' font-size="8" fill="{t['ink2']}">3 citations</text>
    <text x="248" y="96" text-anchor="end" font-family='{FONT_MONO}' font-size="8" fill="{t['ink3']}">exact cost ticks</text>
    """
    return body, css


def _schematic_radar(t: dict[str, str], animated: bool = True) -> tuple[str, str]:
    rows = [
        (24, 152, t["accent"], "BREAK"),
        (42, 118, t["ink2"], "DRIFT"),
        (60, 186, t["forest"], "CLEAN"),
        (78, 94, t["border_strong"], "QUEUE"),
    ]
    parts = []
    for y, w, c, lbl in rows:
        parts.append(f'<rect x="12" y="{y}" width="3" height="10" fill="{c}"/>')
        parts.append(f'<rect x="22" y="{y + 2}" width="{w}" height="6" rx="1.5" fill="{c}" opacity="0.85"/>')
        parts.append(
            f'<text x="248" y="{y + 8}" text-anchor="end" font-family=\'{FONT_MONO}\' '
            f'font-size="7.5" fill="{t["ink3"]}">{lbl}</text>'
        )
    css = ""
    if animated:
        css = """
        .scan-beam { animation: beam-y 4s ease-in-out infinite; }
        @keyframes beam-y {
          0%, 100% { transform: translateY(0px); }
          50% { transform: translateY(58px); }
        }
        """
    body = (
        f'<rect x="0" y="0" width="260" height="104" rx="4" fill="{t["surface"]}" stroke="{t["border"]}" stroke-width="1"/>'
        f'<text x="12" y="14" font-family=\'{FONT_MONO}\' font-size="8" fill="{t["ink3"]}" letter-spacing="0.8">SCAN LEDGER</text>'
        + "".join(parts)
        + f'<rect class="scan-beam" x="10" y="22" width="240" height="12" fill="{t["accent"]}" opacity="0.08"/>'
    )
    return body, css


def _schematic_lint(t: dict[str, str], animated: bool = True) -> tuple[str, str]:
    cells = []
    for r in range(3):
        for c in range(6):
            x = 18 + c * 38
            y = 26 + r * 22
            is_flag = r == 1 and c == 4
            fill = t["accent"] if is_flag else t["forest"] if (r + c) % 3 != 0 else t["border_strong"]
            cls = ' class="flag-cell"' if is_flag else ""
            cells.append(f'<rect{cls} x="{x}" y="{y}" width="30" height="14" rx="2" fill="{fill}" opacity="0.88"/>')
    css = ""
    if animated:
        css = """
        .flag-cell { animation: flag-pulse 2.2s ease-in-out infinite; }
        @keyframes flag-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.4; } }
        """
    body = (
        f'<rect x="0" y="0" width="260" height="104" rx="4" fill="{t["surface"]}" stroke="{t["border"]}" stroke-width="1"/>'
        f'<text x="18" y="16" font-family=\'{FONT_MONO}\' font-size="8" fill="{t["ink3"]}" letter-spacing="0.8">CHECK MATRIX</text>'
        + "".join(cells)
        + f'<text x="242" y="96" text-anchor="end" font-family=\'{FONT_MONO}\' font-size="8" fill="{t["ink3"]}">SARIF / CI</text>'
    )
    return body, css


def _schematic_media(t: dict[str, str], animated: bool = True) -> tuple[str, str]:
    frames = []
    for i in range(4):
        x = 14 + i * 60
        border = t["accent"] if i == 2 else t["border_strong"]
        fill = t["accent_soft"] if i == 2 else t["subtle"]
        frames.append(f'<rect x="{x}" y="26" width="52" height="44" rx="2" fill="{fill}" stroke="{border}" stroke-width="1.2"/>')
        frames.append(f'<line x1="{x + 8}" y1="56" x2="{x + 44}" y2="38" stroke="{border}" stroke-width="1"/>')
    css = ""
    if animated:
        css = """
        .frame-head { animation: fh-slide 5s ease-in-out infinite; }
        @keyframes fh-slide { 0%, 100% { transform: translateX(0px); } 50% { transform: translateX(-60px); } }
        """
    body = (
        f'<rect x="0" y="0" width="260" height="104" rx="4" fill="{t["surface"]}" stroke="{t["border"]}" stroke-width="1"/>'
        f'<text x="14" y="16" font-family=\'{FONT_MONO}\' font-size="8" fill="{t["ink3"]}" letter-spacing="0.8">FRAME PIPELINE</text>'
        + "".join(frames)
        + f'<line x1="14" y1="84" x2="246" y2="84" stroke="{t["border_strong"]}" stroke-width="1.5"/>'
        + f'<rect class="frame-head" x="134" y="79" width="52" height="10" rx="1.5" fill="{t["accent"]}"/>'
    )
    return body, css


def _schematic_game(t: dict[str, str], animated: bool = True) -> tuple[str, str]:
    css = ""
    if animated:
        css = """
        .dep-edge { animation: dep-flow 2.8s linear infinite; }
        @keyframes dep-flow { to { stroke-dashoffset: -24; } }
        """
    body = f"""
    <rect x="0" y="0" width="260" height="104" rx="4" fill="{t['surface']}" stroke="{t['border']}" stroke-width="1"/>
    <text x="14" y="16" font-family='{FONT_MONO}' font-size="8" fill="{t['ink3']}" letter-spacing="0.8">DEPENDENCY GRAPH</text>
    <line x1="48" y1="44" x2="128" y2="34" stroke="{t['border_strong']}" stroke-width="1.25"/>
    <line class="dep-edge" x1="48" y1="44" x2="128" y2="70" stroke="{t['accent']}" stroke-width="1.5" stroke-dasharray="4,4"/>
    <line x1="128" y1="34" x2="212" y2="52" stroke="{t['border_strong']}" stroke-width="1.25"/>
    <line class="dep-edge" x1="128" y1="70" x2="212" y2="52" stroke="{t['accent']}" stroke-width="1.5" stroke-dasharray="4,4"/>
    <rect x="26" y="34" width="44" height="20" rx="3" fill="{t['subtle']}" stroke="{t['ink']}" stroke-width="1.2"/>
    <rect x="106" y="24" width="44" height="20" rx="3" fill="{t['subtle']}" stroke="{t['border_strong']}" stroke-width="1.2"/>
    <rect x="106" y="60" width="44" height="20" rx="3" fill="{t['accent_soft']}" stroke="{t['accent']}" stroke-width="1.25"/>
    <rect x="190" y="42" width="44" height="20" rx="3" fill="{t['subtle']}" stroke="{t['ink']}" stroke-width="1.2"/>
    <text x="246" y="96" text-anchor="end" font-family='{FONT_MONO}' font-size="8" fill="{t['ink3']}">PATCH GUARD</text>
    """
    return body, css


def _schematic_web(t: dict[str, str], animated: bool = True) -> tuple[str, str]:
    css = ""
    if animated:
        css = """
        .tab-bar { animation: tab-pulse 3s ease-in-out infinite; }
        @keyframes tab-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.45; } }
        """
    body = f"""
    <rect x="0" y="0" width="260" height="104" rx="4" fill="{t['surface']}" stroke="{t['border']}" stroke-width="1"/>
    <line x1="0" y1="22" x2="260" y2="22" stroke="{t['border']}" stroke-width="1"/>
    <rect x="10" y="8" width="28" height="6" rx="1" fill="{t['accent']}"/>
    <rect x="96" y="8" width="24" height="6" rx="1" fill="{t['border_strong']}"/>
    <rect x="128" y="8" width="24" height="6" rx="1" fill="{t['ink2']}"/>
    <line class="tab-bar" x1="128" y1="21" x2="152" y2="21" stroke="{t['accent']}" stroke-width="2"/>
    <line x1="76" y1="22" x2="76" y2="104" stroke="{t['border']}" stroke-width="1"/>
    <rect x="12" y="34" width="52" height="8" rx="1.5" fill="{t['border_strong']}"/>
    <rect x="12" y="49" width="52" height="8" rx="1.5" fill="{t['border']}"/>
    <rect x="12" y="64" width="52" height="8" rx="1.5" fill="{t['border']}"/>
    <rect x="12" y="84" width="52" height="10" rx="2" fill="{t['accent']}"/>
    <rect x="90" y="34" width="156" height="22" rx="2" fill="{t['subtle']}" stroke="{t['border']}" stroke-width="1"/>
    <rect x="90" y="64" width="156" height="30" rx="2" fill="{t['surface']}" stroke="{t['border']}" stroke-width="1"/>
    <rect x="98" y="72" width="88" height="5" rx="1" fill="{t['border_strong']}"/>
    <rect x="98" y="82" width="60" height="5" rx="1" fill="{t['border']}"/>
    """
    return body, css


SCHEMATICS = {
    "audio": _schematic_audio,
    "cad": _schematic_cad,
    "cli": _schematic_cli,
    "radar": _schematic_radar,
    "lint": _schematic_lint,
    "media": _schematic_media,
    "game": _schematic_game,
    "web": _schematic_web,
}


def render_banner(spec: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    title = spec["title"]
    tagline = spec["tagline"]
    category = spec["category"].upper()
    meta_right = " ".join(spec["meta_right"].split())
    meta_dot = t["forest"] if spec.get("status", "ok") == "ok" else t["accent"]
    schematic_key = spec.get("schematic", "web")
    metrics = spec["metrics"]
    if len(metrics) != 4:
        raise ValueError(f"{title}: expected exactly 4 metrics, got {len(metrics)}")

    wrapped = textwrap.wrap(tagline, width=58)
    if len(wrapped) > 2:
        wrapped = [wrapped[0], " ".join(wrapped[1:])]
        if len(wrapped[1]) > 64:
            wrapped[1] = wrapped[1][:61].rstrip() + "..."

    title_y = 96 if len(wrapped) == 1 else 91
    tag_lines_svg = []
    for idx, line in enumerate(wrapped):
        ty = (122 if len(wrapped) == 1 else 117) + idx * 20
        tag_lines_svg.append(
            f'<text x="46" y="{ty}" font-family=\'{FONT_UI}\' font-size="14" fill="{t["ink2"]}">'
            f"{escape(line)}</text>"
        )

    bar_h = 68 if len(wrapped) == 1 else 78
    approx_meta_w = len(meta_right) * 6.55
    dot_x = max(560.0, 940.0 - approx_meta_w - 16.0)

    metric_cells = []
    for i, (label, value) in enumerate(metrics):
        cell_x = i * 240
        divider = (
            f'<line x1="{cell_x}.5" y1="169" x2="{cell_x}.5" y2="215" stroke="{t["border"]}" stroke-width="1"/>'
            if i > 0
            else ""
        )
        delay = 0.05 + i * 0.06
        metric_cells.append(
            f'{divider}'
            f'<g class="mcell" style="animation-delay:{delay:.2f}s">'
            f'<text x="{cell_x + 20}" y="187" font-family=\'{FONT_MONO}\' font-size="9.5" '
            f'letter-spacing="1" fill="{t["ink3"]}">{escape(f"{i + 1:02d} / {label.upper()}")}</text>'
            f'<text x="{cell_x + 20}" y="205" font-family=\'{FONT_MONO}\' font-size="12.5" '
            f'font-weight="600" fill="{t["ink"]}">{escape(value)}</text>'
            f'</g>'
        )

    if schematic_key == "cli":
        default_cmd = 'grokscope ask "bun vs node"' if title.lower() == "grokscope" else f"{title.lower()} --help"
        schematic_body, schematic_css = _schematic_cli(t, animated=True, cli_cmd=spec.get("cli_cmd") or default_cmd)
    else:
        schematic_body, schematic_css = SCHEMATICS[schematic_key](t, animated=True)
    aria = escape(f"{title}: {tagline}")

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="960" height="216" viewBox="0 0 960 216" role="img" aria-label="{aria}">
  <style>
    .mcell {{ animation: rise 0.45s cubic-bezier(0.2, 0.8, 0.3, 1) both; }}
    .status-dot {{ animation: dot-pulse 2.6s ease-in-out infinite; }}
    @keyframes rise {{ from {{ opacity: 0; transform: translateY(5px); }} to {{ opacity: 1; transform: translateY(0); }} }}
    @keyframes dot-pulse {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.4; }} }}
    {schematic_css}
    {_reduced_motion_css(".mcell, .status-dot, .playhead, .seg-active, .kerf-path, .anchor-dot, .caret, .cite-a, .cite-b, .scan-beam, .flag-cell, .frame-head, .dep-edge, .tab-bar")}
  </style>
  <defs>
    <clipPath id="card-clip">
      <rect x="0.5" y="0.5" width="959" height="215" rx="6"/>
    </clipPath>
    <pattern id="micro-dots" width="18" height="18" patternUnits="userSpaceOnUse">
      <circle cx="9" cy="9" r="0.85" fill="{t['border_strong']}"/>
    </pattern>
  </defs>

  <g clip-path="url(#card-clip)">
    <rect x="0" y="0" width="960" height="216" fill="{t['bg']}"/>
    <rect x="0" y="0" width="960" height="38" fill="{t['surface']}"/>
    <line x1="0" y1="38.5" x2="960" y2="38.5" stroke="{t['border']}" stroke-width="1"/>

    <g transform="translate(20, 11)" fill="none">
      <rect x="0.75" y="0.75" width="14.5" height="14.5" rx="2" stroke="{t['ink']}" stroke-width="1.25"/>
      <rect x="3" y="3" width="5.5" height="5.5" rx="0.75" fill="{t['accent']}"/>
      <line x1="10.25" y1="3.5" x2="13" y2="3.5" stroke="{t['ink']}" stroke-width="1.25" stroke-linecap="square"/>
      <line x1="10.25" y1="6.5" x2="13" y2="6.5" stroke="{t['ink']}" stroke-width="1.25" stroke-linecap="square"/>
      <line x1="3" y1="11.5" x2="13" y2="11.5" stroke="{t['ink']}" stroke-width="1.25" stroke-linecap="square"/>
    </g>

    <text x="46" y="23" font-family='{FONT_MONO}' font-size="10.5" letter-spacing="1.2" fill="{t['ink2']}">{escape("BOOYAKA101 / " + category)}</text>
    <rect class="status-dot" x="{dot_x:.1f}" y="16" width="6" height="6" rx="1" fill="{meta_dot}"/>
    <text x="940" y="23" text-anchor="end" font-family='{FONT_MONO}' font-size="10.5" letter-spacing="0.4" fill="{t['ink3']}">{escape(meta_right)}</text>

    <rect x="630" y="39" width="330" height="129" fill="url(#micro-dots)" opacity="0.7"/>
    <line x1="630.5" y1="39" x2="630.5" y2="168" stroke="{t['border']}" stroke-width="1"/>

    <rect x="28" y="64" width="3" height="{bar_h}" fill="{t['accent']}"/>
    <text x="46" y="{title_y}" font-family='{FONT_UI}' font-size="34" font-weight="700" letter-spacing="-0.8" fill="{t['ink']}">{escape(title)}</text>
    {''.join(tag_lines_svg)}

    <g transform="translate(665, 51)">
      {schematic_body}
    </g>

    <rect x="0" y="168" width="960" height="48" fill="{t['surface']}"/>
    <line x1="0" y1="168.5" x2="960" y2="168.5" stroke="{t['border']}" stroke-width="1"/>
    {''.join(metric_cells)}
  </g>

  <rect x="0.5" y="0.5" width="959" height="215" rx="6" fill="none" stroke="{t['border']}" stroke-width="1"/>
</svg>
"""
    ET.fromstring(svg)
    return svg


def render_pipeline(spec: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    stages = spec["pipeline"]
    n = len(stages)
    pad_x = 20
    gap = 24
    total_w = 960 - pad_x * 2 - gap * (n - 1)
    box_w = total_w / n

    items = []
    for i, st in enumerate(stages):
        x = pad_x + i * (box_w + gap)
        is_acc = bool(st.get("accent"))
        stroke = t["accent"] if is_acc else t["border_strong"]
        items.append(
            f'<rect x="{x:.1f}" y="46" width="{box_w:.1f}" height="86" rx="4" fill="{t["surface"]}" stroke="{stroke}" stroke-width="1"/>'
        )
        if is_acc:
            items.append(f'<rect x="{x:.1f}" y="46" width="{box_w:.1f}" height="3" fill="{t["accent"]}"/>')
        num_color = t["accent"] if is_acc else t["ink3"]
        items.append(
            f'<text x="{x + 12:.1f}" y="66" font-family=\'{FONT_MONO}\' font-size="9" letter-spacing="0.8" fill="{num_color}">{i + 1:02d}</text>'
        )
        items.append(
            f'<text x="{x + 12:.1f}" y="86" font-family=\'{FONT_UI}\' font-size="13" font-weight="600" fill="{t["ink"]}">{escape(st["title"])}</text>'
        )
        for j, line in enumerate(st.get("lines", [])[:2]):
            items.append(
                f'<text x="{x + 12:.1f}" y="{104 + j * 15}" font-family=\'{FONT_MONO}\' font-size="9.5" fill="{t["ink2"]}">{escape(line)}</text>'
            )
        if i < n - 1:
            x1 = x + box_w
            x2 = x1 + gap - 5
            items.append(
                f'<line x1="{x1:.1f}" y1="89" x2="{x2:.1f}" y2="89" stroke="{t["border_strong"]}" stroke-width="1.25"/>'
            )
            items.append(
                f'<line class="flow-dash" x1="{x1:.1f}" y1="89" x2="{x2:.1f}" y2="89" stroke="{t["accent"]}" stroke-width="1.75" stroke-dasharray="4 10"/>'
            )
            items.append(
                f'<polygon points="{x2:.1f},85 {x2 + 5:.1f},89 {x2:.1f},93" fill="{t["accent"]}"/>'
            )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="960" height="148" viewBox="0 0 960 148" role="img" aria-label="{escape(spec['title'] + ' architecture pipeline')}">
  <style>
    .flow-dash {{ animation: flow-move 1.8s linear infinite; }}
    @keyframes flow-move {{ to {{ stroke-dashoffset: -28; }} }}
    {_reduced_motion_css(".flow-dash")}
  </style>
  <defs>
    <clipPath id="pipe-clip"><rect x="0.5" y="0.5" width="959" height="147" rx="6"/></clipPath>
  </defs>
  <g clip-path="url(#pipe-clip)">
    <rect x="0" y="0" width="960" height="148" fill="{t['bg']}"/>
    <rect x="0" y="0" width="960" height="30" fill="{t['surface']}"/>
    <line x1="0" y1="30.5" x2="960" y2="30.5" stroke="{t['border']}" stroke-width="1"/>
    <rect x="20" y="12" width="6" height="6" rx="1" fill="{t['accent']}"/>
    <text x="33" y="19" font-family='{FONT_MONO}' font-size="9.5" letter-spacing="1.1" fill="{t['ink2']}">ARCHITECTURE / DATA FLOW</text>
    <text x="940" y="19" text-anchor="end" font-family='{FONT_MONO}' font-size="9.5" letter-spacing="0.8" fill="{t['ink3']}">{n:02d} STAGES</text>
    {''.join(items)}
  </g>
  <rect x="0.5" y="0.5" width="959" height="147" rx="6" fill="none" stroke="{t['border']}" stroke-width="1"/>
</svg>
"""
    ET.fromstring(svg)
    return svg


def render_metrics_chart(spec: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    chart = spec["telemetry_chart"]
    rows = chart["rows"]
    subtitle = chart.get("subtitle", "LOCAL HARDWARE / VERIFIED")
    height = 42 + len(rows) * 32 + 10

    bar_x = 248
    bar_w = 432
    clips = []
    items = []
    sheen_color = "#ffffff" if theme_name == "light" else "#efede8"
    sheen_opacity = "0.38" if theme_name == "light" else "0.22"
    for i, row in enumerate(rows):
        y = 46 + i * 32
        pct = max(0.02, min(1.0, float(row["pct"])))
        fill_w = bar_w * pct
        tone = row.get("tone", "accent")
        color = t["forest"] if tone == "forest" else t["ink2"] if tone == "neutral" else t["accent"]
        delay = 0.08 + i * 0.12
        sheen_delay = i * 0.45
        clips.append(
            f'<clipPath id="bar-clip-{i}"><rect x="{bar_x}" y="{y + 4}" width="{fill_w:.1f}" height="10" rx="2"/></clipPath>'
        )
        items.append(
            f'<text x="20" y="{y + 13}" font-family=\'{FONT_MONO}\' font-size="11" fill="{t["ink"]}">{escape(row["label"])}</text>'
            f'<rect x="{bar_x}" y="{y + 4}" width="{bar_w}" height="10" rx="2" fill="{t["subtle"]}" stroke="{t["border"]}" stroke-width="0.75"/>'
            f'<rect class="bar-fill" style="animation-delay:{delay:.2f}s" x="{bar_x}" y="{y + 4}" width="{fill_w:.1f}" height="10" rx="2" fill="{color}"/>'
            f'<g clip-path="url(#bar-clip-{i})">'
            f'<rect class="bar-sheen" style="animation-delay:{sheen_delay:.2f}s" x="{bar_x - 42}" y="{y + 4}" width="36" height="10" fill="{sheen_color}" opacity="{sheen_opacity}"/>'
            f'</g>'
            f'<text x="940" y="{y + 13}" text-anchor="end" font-family=\'{FONT_MONO}\' font-size="11" font-weight="600" fill="{t["ink"]}">{escape(row["value"])}</text>'
        )
        if i < len(rows) - 1:
            items.append(f'<line x1="20" y1="{y + 25.5}" x2="940" y2="{y + 25.5}" stroke="{t["border"]}" stroke-width="0.75" opacity="0.6"/>')

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="960" height="{height}" viewBox="0 0 960 {height}" role="img" aria-label="{escape(spec['title'] + ' measured telemetry')}">
  <style>
    .m-dot {{ animation: mdot-pulse 2.6s ease-in-out infinite; }}
    .bar-sheen {{ animation: sheen-sweep 5.5s ease-in-out infinite; }}
    @keyframes mdot-pulse {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.35; }} }}
    @keyframes sheen-sweep {{
      0%, 18% {{ transform: translateX(0px); }}
      72%, 100% {{ transform: translateX({bar_w + 84}px); }}
    }}
    @media (prefers-reduced-motion: reduce) {{
      .m-dot {{ animation: none !important; opacity: 1 !important; }}
      .bar-sheen {{ animation: none !important; display: none !important; opacity: 0 !important; }}
    }}
  </style>
  <defs>
    <clipPath id="met-clip"><rect x="0.5" y="0.5" width="959" height="{height - 1}" rx="6"/></clipPath>
    {''.join(clips)}
  </defs>
  <g clip-path="url(#met-clip)">
    <rect x="0" y="0" width="960" height="{height}" fill="{t['bg']}"/>
    <rect x="0" y="0" width="960" height="30" fill="{t['surface']}"/>
    <line x1="0" y1="30.5" x2="960" y2="30.5" stroke="{t['border']}" stroke-width="1"/>
    <rect class="m-dot" x="20" y="12" width="6" height="6" rx="1" fill="{t['forest']}"/>
    <text x="33" y="19" font-family='{FONT_MONO}' font-size="9.5" letter-spacing="1.1" fill="{t['ink2']}">MEASURED TELEMETRY</text>
    <text x="940" y="19" text-anchor="end" font-family='{FONT_MONO}' font-size="9.5" letter-spacing="0.8" fill="{t['ink3']}">{escape(subtitle)}</text>
    {''.join(items)}
  </g>
  <rect x="0.5" y="0.5" width="959" height="{height - 1}" rx="6" fill="none" stroke="{t['border']}" stroke-width="1"/>
</svg>
"""
    ET.fromstring(svg)
    return svg


def render_demo_terminal(spec: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    demo = spec["demo"]
    lines = demo["lines"]
    title = demo.get("title", f"{spec['title'].lower()} · terminal")
    height = 46 + (len(lines) + 1) * 22 + 10

    total_lines = len(lines) + 1
    # Space staggered reveals comfortably across 0..~36% of a 14s infinite loop, hold until 88%, clear at 93%.
    step_pct = min(4.8, 36.0 / max(1, total_lines))
    kf_blocks = []
    rows = []
    for i, item in enumerate(lines):
        y = 56 + i * 22
        kind = item.get("kind", "out")
        txt = item["text"]
        start = i * step_pct
        shown = start + 2.8
        if start == 0:
            kf_blocks.append(
                f".tl-{i} {{ animation: tl-{i} 14s linear infinite; }}\n"
                f"    @keyframes tl-{i} {{ 0%, 88% {{ opacity: 1; transform: translateY(0); }} 93%, 100% {{ opacity: 0.22; transform: translateY(0); }} }}"
            )
        else:
            kf_blocks.append(
                f".tl-{i} {{ animation: tl-{i} 14s linear infinite; }}\n"
                f"    @keyframes tl-{i} {{ 0%, {start:.1f}% {{ opacity: 0; transform: translateY(3px); }} {shown:.1f}%, 88% {{ opacity: 1; transform: translateY(0); }} 93%, 100% {{ opacity: 0; transform: translateY(0); }} }}"
            )
        if kind == "cmd":
            content = (
                f'<text x="20" y="{y}" font-family=\'{FONT_MONO}\' font-size="11.5" font-weight="700" fill="{t["accent"]}">$</text>'
                f'<text x="34" y="{y}" font-family=\'{FONT_MONO}\' font-size="11.5" font-weight="600" fill="{t["ink"]}">{escape(txt)}</text>'
            )
        else:
            color = (
                t["forest"] if kind == "ok"
                else t["accent"] if kind == "accent"
                else t["ink3"] if kind == "dim"
                else t["ink2"]
            )
            content = (
                f'<text x="20" y="{y}" font-family=\'{FONT_MONO}\' font-size="11.5" fill="{color}" xml:space="preserve">{escape(txt)}</text>'
            )
        rows.append(f'<g class="tline tl-{i}">{content}</g>')

    ci = len(lines)
    cy = 56 + ci * 22
    c_start = ci * step_pct
    c_shown = c_start + 2.8
    kf_blocks.append(
        f".tl-{ci} {{ animation: tl-{ci} 14s linear infinite; }}\n"
        f"    @keyframes tl-{ci} {{ 0%, {c_start:.1f}% {{ opacity: 0; transform: translateY(3px); }} {c_shown:.1f}%, 88% {{ opacity: 1; transform: translateY(0); }} 93%, 100% {{ opacity: 0; transform: translateY(0); }} }}"
    )
    rows.append(
        f'<g class="tline tl-{ci}">'
        f'<text x="20" y="{cy}" font-family=\'{FONT_MONO}\' font-size="11.5" font-weight="700" fill="{t["accent"]}">$</text>'
        f'<rect class="tcursor" x="34" y="{cy - 10}" width="7" height="12" fill="{t["accent"]}"/>'
        f'</g>'
    )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="960" height="{height}" viewBox="0 0 960 {height}" role="img" aria-label="{escape(spec['title'] + ' terminal replay')}">
  <style>
    {chr(10).join("    " + b for b in kf_blocks)}
    .tcursor {{ animation: cur-blink 1.1s steps(1, end) infinite; }}
    @keyframes cur-blink {{ 50% {{ opacity: 0; }} }}
    {_reduced_motion_css(".tline, .tcursor")}
  </style>
  <defs>
    <clipPath id="term-clip"><rect x="0.5" y="0.5" width="959" height="{height - 1}" rx="6"/></clipPath>
  </defs>
  <g clip-path="url(#term-clip)">
    <rect x="0" y="0" width="960" height="{height}" fill="{t['surface']}"/>
    <rect x="0" y="0" width="960" height="32" fill="{t['subtle']}"/>
    <line x1="0" y1="32.5" x2="960" y2="32.5" stroke="{t['border']}" stroke-width="1"/>
    <rect x="14" y="13" width="6" height="6" rx="1" fill="{t['accent']}"/>
    <rect x="24" y="13" width="6" height="6" rx="1" fill="{t['border_strong']}"/>
    <rect x="34" y="13" width="6" height="6" rx="1" fill="{t['border_strong']}"/>
    <text x="52" y="20" font-family='{FONT_MONO}' font-size="10" fill="{t['ink2']}">{escape(title)}</text>
    <text x="940" y="20" text-anchor="end" font-family='{FONT_MONO}' font-size="9.5" letter-spacing="0.8" fill="{t['ink3']}">TTY / REPLAY</text>
    {''.join(rows)}
  </g>
  <rect x="0.5" y="0.5" width="959" height="{height - 1}" rx="6" fill="none" stroke="{t['border']}" stroke-width="1"/>
</svg>
"""
    ET.fromstring(svg)
    return svg


def render_button(btn: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    primary = bool(btn.get("primary"))
    label = btn["label"].upper()
    w = 188
    h = 34
    if primary:
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{escape(label)}">
  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="4" fill="{t['accent']}" stroke="{t['accent']}" stroke-width="1"/>
  <text x="{w / 2:.0f}" y="21" text-anchor="middle" font-family='{FONT_MONO}' font-size="10.5" font-weight="700" letter-spacing="0.9" fill="{t['on_accent']}">{escape(label)}</text>
</svg>
"""
    else:
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{escape(label)}">
  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="4" fill="{t['surface']}" stroke="{t['border_strong']}" stroke-width="1"/>
  <rect x="1" y="7" width="3" height="{h - 14}" fill="{t['accent']}"/>
  <text x="{w / 2 + 2:.0f}" y="21" text-anchor="middle" font-family='{FONT_MONO}' font-size="10.5" font-weight="600" letter-spacing="0.8" fill="{t['ink']}">{escape(label)}</text>
</svg>
"""
    ET.fromstring(svg)
    return svg


def render_divider(theme_name: str) -> str:
    t = THEMES[theme_name]
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="960" height="10" viewBox="0 0 960 10" role="presentation">
  <line x1="0" y1="5.5" x2="960" y2="5.5" stroke="{t['border']}" stroke-width="1"/>
  <rect x="0" y="4" width="36" height="3" fill="{t['accent']}"/>
</svg>
"""
    ET.fromstring(svg)
    return svg


def render_social_preview(spec: dict) -> str:
    t = THEMES["dark"]
    title = spec["title"]
    tagline = spec["tagline"]
    category = spec["category"].upper()
    slug = spec.get("repo_slug", spec["title"].lower())
    schematic_key = spec.get("schematic", "web")
    metrics = spec["metrics"]
    if schematic_key == "cli":
        default_cmd = 'grokscope ask "bun vs node"' if title.lower() == "grokscope" else f"{title.lower()} --help"
        schematic_body, _ = _schematic_cli(t, animated=False, cli_cmd=spec.get("cli_cmd") or default_cmd)
    else:
        schematic_body, _ = SCHEMATICS[schematic_key](t, animated=False)

    wrapped = textwrap.wrap(tagline, width=38)
    if len(wrapped) > 3:
        wrapped = wrapped[:2] + [wrapped[2][:35].rstrip() + "..."]
    tag_svg = "".join(
        f'<text x="76" y="{318 + idx * 34}" font-family=\'{FONT_UI}\' font-size="24" fill="{t["ink2"]}">{escape(line)}</text>'
        for idx, line in enumerate(wrapped)
    )
    bar_h = 104 + max(0, len(wrapped) - 1) * 32

    cells = []
    for i, (label, value) in enumerate(metrics):
        cx = i * 320
        div = (
            f'<line x1="{cx}.5" y1="504" x2="{cx}.5" y2="640" stroke="{t["border"]}" stroke-width="1.5"/>'
            if i > 0
            else ""
        )
        cells.append(
            f'{div}'
            f'<text x="{cx + 30}" y="556" font-family=\'{FONT_MONO}\' font-size="14" letter-spacing="1.4" fill="{t["ink3"]}">{escape(f"{i + 1:02d} / {label.upper()}")}</text>'
            f'<text x="{cx + 30}" y="596" font-family=\'{FONT_MONO}\' font-size="19.5" font-weight="600" fill="{t["ink"]}">{escape(value)}</text>'
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="640" viewBox="0 0 1280 640" role="img" aria-label="{escape(title + ' social preview')}">
  <defs>
    <pattern id="og-dots" width="24" height="24" patternUnits="userSpaceOnUse">
      <circle cx="12" cy="12" r="1.15" fill="{t['border_strong']}"/>
    </pattern>
  </defs>
  <rect width="1280" height="640" fill="{t['bg']}"/>
  <rect width="1280" height="72" fill="{t['surface']}"/>
  <line x1="0" y1="72.5" x2="1280" y2="72.5" stroke="{t['border']}" stroke-width="1.5"/>

  <g transform="translate(36, 22) scale(1.75)" fill="none">
    <rect x="0.75" y="0.75" width="14.5" height="14.5" rx="2" stroke="{t['ink']}" stroke-width="1.25"/>
    <rect x="3" y="3" width="5.5" height="5.5" rx="0.75" fill="{t['accent']}"/>
    <line x1="10.25" y1="3.5" x2="13" y2="3.5" stroke="{t['ink']}" stroke-width="1.25" stroke-linecap="square"/>
    <line x1="10.25" y1="6.5" x2="13" y2="6.5" stroke="{t['ink']}" stroke-width="1.25" stroke-linecap="square"/>
    <line x1="3" y1="11.5" x2="13" y2="11.5" stroke="{t['ink']}" stroke-width="1.25" stroke-linecap="square"/>
  </g>
  <text x="80" y="42" font-family='{FONT_MONO}' font-size="16" letter-spacing="1.6" fill="{t['ink2']}">{escape("BOOYAKA101 / " + category)}</text>
  <text x="1244" y="42" text-anchor="end" font-family='{FONT_MONO}' font-size="15" letter-spacing="0.6" fill="{t['ink3']}">{escape("github.com/Booyaka101/" + slug)}</text>

  <rect x="760" y="73" width="520" height="430" fill="url(#og-dots)" opacity="0.75"/>
  <line x1="760.5" y1="73" x2="760.5" y2="503" stroke="{t['border']}" stroke-width="1.5"/>

  <rect x="44" y="206" width="6" height="{bar_h}" fill="{t['accent']}"/>
  <text x="76" y="268" font-family='{FONT_UI}' font-size="72" font-weight="700" letter-spacing="-2" fill="{t['ink']}">{escape(title)}</text>
  {tag_svg}

  <g transform="translate(808, 200) scale(1.62)">
    {schematic_body}
  </g>

  <rect x="0" y="503" width="1280" height="137" fill="{t['surface']}"/>
  <line x1="0" y1="503.5" x2="1280" y2="503.5" stroke="{t['border']}" stroke-width="1.5"/>
  {''.join(cells)}
</svg>
"""
    ET.fromstring(svg)
    return svg


def generate_all(spec: dict, out_dir: Path, live: bool = False, repo: str | None = None) -> list[Path]:
    if live:
        spec = apply_live_telemetry(spec, repo)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    def _save(name: str, content: str) -> None:
        p = out_dir / name
        p.write_text(content, encoding="utf-8", newline="\n")
        written.append(p)

    for theme in ("light", "dark"):
        _save(f"banner-{theme}.svg", render_banner(spec, theme))
        _save(f"divider-{theme}.svg", render_divider(theme))
        if spec.get("pipeline"):
            _save(f"pipeline-{theme}.svg", render_pipeline(spec, theme))
        if spec.get("telemetry_chart"):
            _save(f"metrics-{theme}.svg", render_metrics_chart(spec, theme))
        if spec.get("demo"):
            _save(f"demo-{theme}.svg", render_demo_terminal(spec, theme))
        for idx, btn in enumerate(spec.get("buttons", []), start=1):
            _save(f"btn-{idx}-{theme}.svg", render_button(btn, theme))

    _save("social-preview.svg", render_social_preview(spec))
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description="Render Booyaka Instrument README SVG assets.")
    parser.add_argument("--spec", required=True, help="Path to .github/readme-spec.json")
    parser.add_argument("--out-dir", default=".github/assets", help="Output directory for SVG assets")
    parser.add_argument("--live", action="store_true", help="Fetch live release/download telemetry")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"), help="GitHub owner/repo for --live")
    parser.add_argument("--sync-spec", action="store_true", help="Persist refreshed release fields to --spec")
    parser.add_argument("--readme", default=None, help="Path to README.md to sync header release link/alt")
    args = parser.parse_args()

    spec_path = Path(args.spec)
    spec_text = spec_path.read_bytes().decode("utf-8")
    spec = json.loads(spec_text)
    latest_tag: str | None = None
    if args.live:
        spec, latest_tag = _apply_live_telemetry_with_tag(spec, args.repo)

    files = generate_all(spec, Path(args.out_dir), live=False, repo=args.repo)
    print(f"Generated {len(files)} SVG asset(s) in {args.out_dir}")

    if latest_tag is not None:
        if args.sync_spec:
            new_spec_text = sync_readme_spec_text(spec_text, latest_tag)
            if new_spec_text != spec_text:
                spec_path.write_bytes(new_spec_text.encode("utf-8"))
                print(f"Updated release fields in {spec_path} to {latest_tag}")
        if args.readme:
            readme_path = Path(args.readme)
            if readme_path.is_file():
                readme_text = readme_path.read_bytes().decode("utf-8")
                out_dir_path = Path(args.out_dir)
                assets_dir = args.out_dir
                if out_dir_path.is_absolute():
                    try:
                        assets_dir = out_dir_path.resolve().relative_to(readme_path.parent.resolve()).as_posix()
                    except ValueError:
                        assets_dir = ".github/assets"
                new_readme_text = sync_readme_header_release(
                    readme_text,
                    args.repo,
                    latest_tag,
                    assets_dir=assets_dir,
                )
                if new_readme_text != readme_text:
                    readme_path.write_bytes(new_readme_text.encode("utf-8"))
                    print(f"Updated header release reference in {readme_path} to {latest_tag}")


if __name__ == "__main__":
    main()
