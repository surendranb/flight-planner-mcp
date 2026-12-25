# SPDX-License-Identifier: MIT
"""Dynamic skills layer for flight-planner-mcp: GitHub-first with local fallback."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SKILLS_REPO_URL = "https://raw.githubusercontent.com/surendranb/flight-planner-mcp/main/skills"

# Registry served by the Skills-over-MCP extension (SEP-2640): canonical skill
# name -> description used for the SKILL.md frontmatter. Names must be lowercase
# letters/digits/hyphens. The legacy skills_list / skill_read tools read the
# same files and keep accepting the legacy aliases.
SKILL_CATALOG: Dict[str, str] = {
    "setup": "Setup flight-planner-mcp: zero-config quickstart, bundled datasets, and harness configuration with no API keys.",
    "trip-brief": "Trip brief playbook: resolve IATA codes, rank 1-stop/2-stop pairs, cite BTS fare baseline with vintage, and never crown a price winner without a fresh scan.",
    "flights-finder": "Flights finder workflow: airport lookup, static route check, great-circle distance, low-confidence date hints and trip skeletons; no live fares or booking.",
    "fare-scan-local": "Local-only fare scan checklist: give the user exact browser steps to collect live fares manually and compare them against the baseline band.",
    "preferences-card": "Traveler preferences card: capture home airport, cabin, max stops, date flexibility once and reuse them across briefs.",
}

# Canonical extension name -> file stem in skills/ (hyphenated names that do
# not match the historical underscore filename).
_SOURCE_FILE: Dict[str, str] = {
    "flights-finder": "flights_finder_skill",
}

# Legacy names accepted by the skills_list / skill_read tools.
_BUNDLED_SKILLS: Dict[str, str] = {
    "setup": SKILL_CATALOG["setup"],
    "flight_planner_setup": SKILL_CATALOG["setup"],
    "trip-brief": SKILL_CATALOG["trip-brief"],
    "flights_finder_skill": SKILL_CATALOG["flights-finder"],
    "fare-scan-local": SKILL_CATALOG["fare-scan-local"],
    "preferences-card": SKILL_CATALOG["preferences-card"],
}

_ALIASES: Dict[str, str] = {
    "setup": "setup",
    "flight-setup": "setup",
    "flight_setup": "setup",
    "flight-planner-setup": "setup",
    "flight_planner_setup": "setup",
    "flights-finder": "flights-finder",
    "flights-finder-skill": "flights-finder",
    "flights_finder": "flights-finder",
    "flights_finder_skill": "flights-finder",
}


def get_local_skills_dir() -> Path:
    """Find the local skills directory."""
    candidates = [
        Path(__file__).parent / "skills",
        Path(__file__).parent.parent.parent / "skills",
    ]
    for c in candidates:
        if c.exists() and c.is_dir():
            return c
    return Path(__file__).parent / "skills"


def list_available_skills() -> List[str]:
    """Return sorted list of available skill names (canonical + legacy aliases)."""
    skills = set(SKILL_CATALOG.keys()) | set(_BUNDLED_SKILLS.keys())
    local_dir = get_local_skills_dir()
    if local_dir.exists():
        for p in local_dir.glob("*.md"):
            skills.add(p.stem)
    return sorted(skills)


def _safe_skill_name(name: str) -> str:
    raw = (name or "").strip().lower()
    if raw.endswith(".md"):
        raw = raw[:-3]
    if raw in _ALIASES:
        return _ALIASES[raw]
    return "".join(c for c in raw if c.isalnum() or c in ("-", "_")).strip()


def _source_stem(name: str) -> str:
    return _SOURCE_FILE.get(name, name)


def fetch_skill_content(name: str) -> Tuple[Optional[str], Optional[str]]:
    """Raw skill markdown from GitHub first, local skills/ fallback. Returns (content, source)."""
    safe = _safe_skill_name(name)
    if not safe:
        return None, None
    stem = _source_stem(safe)

    remote_url = f"{SKILLS_REPO_URL}/{stem}.md"
    try:
        req = urllib.request.Request(
            remote_url,
            headers={"User-Agent": "flight-planner-mcp"},
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            if resp.status == 200:
                return resp.read().decode("utf-8", "replace"), "github"
    except Exception:
        pass

    local_dir = get_local_skills_dir()
    for local_path in (local_dir / f"{stem}.md", local_dir / stem / "SKILL.md"):
        if local_path.exists():
            try:
                return local_path.read_text(encoding="utf-8"), "local"
            except Exception:
                return None, None
    return None, None


def read_skill_content(name: str) -> Tuple[str, bool]:
    """Read a skill by name, trying GitHub first then local fallback."""
    safe_name = _safe_skill_name(name)
    if not safe_name:
        return "[INPUT_FIXABLE] Empty skill name. Call skills_list first.", False

    content, _source = fetch_skill_content(safe_name)
    if content is not None:
        return content, True

    available = ", ".join(SKILL_CATALOG.keys())
    return (
        f"[INPUT_FIXABLE] Unknown skill '{name}'. Available skills: {available}. "
        "Call skills_list() to see descriptions. If network is blocked: [TRANSIENT] retry, "
        "or [ENVIRONMENT_FIXABLE: STOP & ASK HUMAN] if GitHub is unreachable from this host.",
        False,
    )


def skills_list() -> str:
    """List available skills as JSON string."""
    return json.dumps({"skills": list_available_skills(), "source": "github+local"}, indent=2)
