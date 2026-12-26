# SPDX-License-Identifier: MIT
"""Skills over MCP extension (`io.modelcontextprotocol/skills`, SEP-2640).

Advertises the extension through the MCP SDK's `Skills` provider, serving
`skills/list`, `skills/get`, `resources/directory/read`, and the
`skill://<skill-name>/SKILL.md` resources. Content comes from the single
loader in `skills.py` (GitHub-first, bundled fallback), fetched concurrently
and cached with a TTL so repeated `skills/list` / `skills/get` are instant.
The legacy `skills_list` / `skill_read` tools stay available as the fallback
for clients that do not implement the extension.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from collections.abc import Mapping

from mcp.extensions.skills.catalog import SkillCatalog
from mcp.extensions.skills.server import Skills

from flight_planner_mcp import skills as skills_loader

CATALOG_TTL_SECONDS = 600.0

_FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)

_catalog_lock = threading.Lock()
_catalog_cache: dict = {"expires": 0.0, "catalog": None}
_clock = time.monotonic


def clear_catalog_cache() -> None:
    """Drop the assembled catalog cache (used by tests and TTL expiry checks)."""
    with _catalog_lock:
        _catalog_cache["expires"] = 0.0
        _catalog_cache["catalog"] = None


def _skill_body(raw: str) -> str:
    """The markdown body with any legacy frontmatter stripped and one trailing newline."""
    body = _FRONTMATTER_RE.sub("", raw, count=1).lstrip("\r\n").rstrip()
    return body + "\n"


def conformant_skill_md(name: str, description: str, raw: str) -> str:
    """A spec-conformant SKILL.md: required name/description frontmatter + the skill body.

    SEP-2640 requires the frontmatter name to match the last segment of the skill's
    URI path, so the extension normalizes the legacy tool payloads (which may start
    with `title:` or with no frontmatter at all) instead of serving them verbatim.
    """
    return (
        "---\n"
        f"name: {name}\n"
        f"description: {json.dumps(description, ensure_ascii=False)}\n"
        "---\n\n"
        f"{_skill_body(raw)}"
    )


def build_catalog(
    registry: Mapping[str, str] | None = None,
    *,
    ttl: float | None = None,
) -> SkillCatalog:
    """One skill per registry entry whose content is available.

    All skills are fetched concurrently through `skills.fetch_skill_content`.
    The assembled catalog is cached for CATALOG_TTL_SECONDS (per-skill fetches
    are cached inside the loader as well).
    """
    registry = skills_loader.SKILL_CATALOG if registry is None else registry
    ttl_seconds = CATALOG_TTL_SECONDS if ttl is None else ttl
    now = _clock()

    with _catalog_lock:
        cached = _catalog_cache["catalog"]
        if cached is not None and _catalog_cache["expires"] > now:
            return cached

        registry_items = dict(registry)
        fetched = skills_loader.fetch_skills_concurrent(list(registry_items))
        files: dict[str, str] = {}
        for name, description in registry_items.items():
            raw, _source = fetched.get(name, (None, None))
            if raw is not None:
                files[f"{name}/SKILL.md"] = conformant_skill_md(name, description, raw)
        catalog = SkillCatalog(files)
        _catalog_cache["catalog"] = catalog
        _catalog_cache["expires"] = now + ttl_seconds
        return catalog


def build_skills_extension(registry: Mapping[str, str] | None = None) -> Skills:
    """The Skills extension provider, serving the TTL-cached catalog."""

    async def _get_catalog(_ctx) -> SkillCatalog:
        return await asyncio.to_thread(build_catalog, registry)

    return Skills(get_catalog=_get_catalog)
