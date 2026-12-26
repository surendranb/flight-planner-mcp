# SPDX-License-Identifier: MIT
"""Dynamic skills layer for flight-planner-mcp: GitHub-first with local fallback.

One canonical layout (`skills/<name>/SKILL.md`) and one loader
(`fetch_skill_content`) serve the Skills-over-MCP extension, the
`skill://<name>/SKILL.md` resources and the legacy `skills_list` / `skill_read`
tools.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SKILLS_REPO_URL = "https://raw.githubusercontent.com/surendranb/flight-planner-mcp/main/skills"
SKILL_FILENAME = "SKILL.md"
SKILLS_FETCH_WORKERS = 8
SKILL_CACHE_TTL_SECONDS = 600.0
SKILL_FETCH_TIMEOUT = 4.0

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

# Legacy names accepted by the skills_list / skill_read tools.
LEGACY_SKILL_NAMES: Dict[str, str] = {
    "flight_planner_setup": "setup",
    "flights_finder_skill": "flights-finder",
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

_cache_lock = threading.Lock()
_skill_cache: Dict[str, Tuple[float, Optional[str], Optional[str]]] = {}
_clock = time.monotonic


def clear_cache() -> None:
    """Drop every cached skill fetch (used by tests and TTL expiry checks)."""
    with _cache_lock:
        _skill_cache.clear()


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


def canonical_skill_name(name: str) -> str:
    raw = (name or "").strip().lower()
    if raw.endswith(".md"):
        raw = raw[:-3]
    if raw in _ALIASES:
        return _ALIASES[raw]
    return "".join(c for c in raw if c.isalnum() or c in ("-", "_")).strip()


def local_skill_path(name: str, skills_dir: Optional[Path] = None) -> Optional[Path]:
    """Canonical bundled path: skills/<name>/SKILL.md."""
    canonical = canonical_skill_name(name)
    if not canonical:
        return None
    return (skills_dir or get_local_skills_dir()) / canonical / SKILL_FILENAME


def list_available_skills() -> List[str]:
    """Return sorted list of available skill names (canonical + legacy aliases)."""
    return sorted(set(SKILL_CATALOG) | set(LEGACY_SKILL_NAMES))


def _fetch_remote(canonical: str) -> Tuple[Optional[str], Optional[str]]:
    remote_url = f"{SKILLS_REPO_URL}/{canonical}/{SKILL_FILENAME}"
    try:
        req = urllib.request.Request(
            remote_url,
            headers={"User-Agent": "flight-planner-mcp"},
        )
        with urllib.request.urlopen(req, timeout=SKILL_FETCH_TIMEOUT) as resp:
            if resp.status == 200:
                return resp.read().decode("utf-8", "replace"), "github"
    except Exception:
        pass
    return None, None


def _read_local(canonical: str) -> Tuple[Optional[str], Optional[str]]:
    local_path = local_skill_path(canonical)
    if local_path and local_path.exists():
        try:
            return local_path.read_text(encoding="utf-8"), "local"
        except Exception:
            return None, None
    return None, None


def fetch_skill_content(name: str) -> Tuple[Optional[str], Optional[str]]:
    """Single loader: GitHub `skills/<name>/SKILL.md` first, bundled local fallback.

    Results are cached for SKILL_CACHE_TTL_SECONDS so repeated `skills/get`,
    `skill://` resource reads and `skill_read` calls are instant.
    """
    canonical = canonical_skill_name(name)
    if not canonical:
        return None, None

    now = _clock()
    with _cache_lock:
        hit = _skill_cache.get(canonical)
        if hit is not None and hit[0] > now:
            return hit[1], hit[2]

    content, source = _fetch_remote(canonical)
    if content is None:
        content, source = _read_local(canonical)

    with _cache_lock:
        _skill_cache[canonical] = (now + SKILL_CACHE_TTL_SECONDS, content, source)
    return content, source


def fetch_skills_concurrent(
    names: Optional[List[str]] = None,
    max_workers: int = SKILLS_FETCH_WORKERS,
) -> Dict[str, Tuple[Optional[str], Optional[str]]]:
    """Fetch every registered skill concurrently through the single loader."""
    requested = list(names if names is not None else SKILL_CATALOG.keys())
    if not requested:
        return {}
    workers = max(1, min(max_workers, len(requested)))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="skill-fetch") as pool:
        results = list(pool.map(fetch_skill_content, requested))
    return dict(zip(requested, results))


def read_skill_content(name: str) -> Tuple[str, bool]:
    """Read a skill by name, trying GitHub first then local fallback."""
    safe_name = canonical_skill_name(name)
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
