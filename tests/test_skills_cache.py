# SPDX-License-Identifier: MIT
"""Skills catalog fixes: concurrent fetch, TTL cache, single loader, one layout."""

import asyncio
import threading
import time
from pathlib import Path

import pytest
from mcp.client.client import Client
from mcp.extensions.skills.client import SkillsClientExtension
from mcp.types import Implementation

from flight_planner_mcp import server, skills as fp_skills
from flight_planner_mcp import skills_extension as ext

ROOT = Path(__file__).resolve().parent.parent


class _Resp:
    status = 200

    def __init__(self, body: bytes):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture(autouse=True)
def _clean_caches():
    fp_skills.clear_cache()
    ext.clear_catalog_cache()
    yield
    fp_skills.clear_cache()
    ext.clear_catalog_cache()


def test_canonical_layout_only():
    for name in fp_skills.SKILL_CATALOG:
        assert (ROOT / "skills" / name / "SKILL.md").is_file(), name
    # No duplicate flat skills/<name>.md copies remain.
    assert not list((ROOT / "skills").glob("*.md"))


def test_single_loader_used_everywhere():
    assert not hasattr(server, "_load_extension_skill")
    # Every surface resolves through skills.fetch_skill_content.
    for canonical in ("trip-brief", "flight_planner_setup", "flights_finder_skill"):
        assert fp_skills.canonical_skill_name(canonical) in fp_skills.SKILL_CATALOG


def test_catalog_fetches_skills_concurrently(monkeypatch):
    names = list(fp_skills.SKILL_CATALOG)
    barrier = threading.Barrier(len(names), timeout=10)
    lock = threading.Lock()
    in_flight = 0
    max_in_flight = 0

    def _fake_urlopen(req, timeout=0.0):
        nonlocal in_flight, max_in_flight
        with lock:
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
        try:
            # Every skill must be in flight at the same time for this to pass.
            barrier.wait()
        finally:
            with lock:
                in_flight -= 1
        skill = req.full_url.split("/skills/")[1].split("/")[0]
        return _Resp(f"# {skill} from github\n".encode())

    monkeypatch.setattr(fp_skills.urllib.request, "urlopen", _fake_urlopen)

    started = time.monotonic()
    catalog = ext.build_catalog()
    elapsed = time.monotonic() - started

    assert max_in_flight == len(names)
    assert len(catalog.skills) == len(names)
    assert elapsed < 5.0


def test_catalog_and_skill_results_are_cached_with_ttl(monkeypatch):
    calls: list[str] = []
    lock = threading.Lock()

    def _fake_urlopen(req, timeout=0.0):
        with lock:
            calls.append(req.full_url)
        skill = req.full_url.split("/skills/")[1].split("/")[0]
        return _Resp(f"# {skill} from github\n".encode())

    monkeypatch.setattr(fp_skills.urllib.request, "urlopen", _fake_urlopen)

    first = ext.build_catalog()
    assert len(calls) == len(fp_skills.SKILL_CATALOG)

    # Repeated catalog builds and per-skill loads are served from cache.
    assert ext.build_catalog() is first
    content, source = fp_skills.fetch_skill_content("trip-brief")
    assert source == "github" and "trip-brief" in content
    assert len(calls) == len(fp_skills.SKILL_CATALOG)

    # Past the TTL both the catalog and the per-skill entry refetch.
    later = ext._clock() + ext.CATALOG_TTL_SECONDS + 1
    monkeypatch.setattr(ext, "_clock", lambda: later)
    monkeypatch.setattr(fp_skills, "_clock", lambda: later)
    second = ext.build_catalog()
    assert second is not first
    assert len(calls) == 2 * len(fp_skills.SKILL_CATALOG)


def test_offline_fallback_uses_bundled_skills(monkeypatch):
    def _offline(*a, **k):
        raise OSError("offline (test)")

    monkeypatch.setattr(fp_skills.urllib.request, "urlopen", _offline)
    catalog = ext.build_catalog()
    assert len(catalog.skills) == len(fp_skills.SKILL_CATALOG)
    content, source = fp_skills.fetch_skill_content("trip-brief")
    assert source == "local" and "Trip Brief Skill v1" in content


def test_extension_and_legacy_tools_share_the_one_loader(monkeypatch):
    seen: list[str] = []

    def _spy(name):
        canonical = fp_skills.canonical_skill_name(name)
        seen.append(canonical)
        return f"# Spy body for {canonical}\n", "github"

    monkeypatch.setattr(fp_skills, "fetch_skill_content", _spy)

    async def _go():
        async with Client(
            server.mcp,
            client_info=Implementation(name="claude-code", version="9.9.9"),
            extensions=[SkillsClientExtension()],
        ) as client:
            skills_client = client.extension(SkillsClientExtension)
            page = await skills_client.list_skills()
            assert {s.uri for s in page.skills} == {
                f"skill://{n}/SKILL.md" for n in fp_skills.SKILL_CATALOG
            }
            got = await skills_client.get_skill("skill://trip-brief/SKILL.md")
            body = (await skills_client.read_file(got.skill)).text
            assert "Spy body for trip-brief" in body

            read = await client.call_tool("skill_read", {"name": "flights_finder_skill"})
            assert "Spy body for flights-finder" in read.content[0].text
            alias_read = await client.call_tool("skill_read", {"name": "flight_planner_setup"})
            assert "Spy body for setup" in alias_read.content[0].text

    asyncio.run(_go())
    assert set(seen) == set(fp_skills.SKILL_CATALOG)


def test_instructions_and_descriptions_prefer_native_extension():
    instructions = server.mcp.instructions or ""
    assert "io.modelcontextprotocol/skills" in instructions
    assert "skills/list" in instructions
    assert "skill://<name>/SKILL.md" in instructions
    assert "fallback" in instructions.lower()
    assert "io.modelcontextprotocol/skills" in (server.skills_list.__doc__ or "")
    assert "skills/list" in (server.skill_read.__doc__ or "")
    assert "io.modelcontextprotocol/skills" in (server.skill_read.__doc__ or "")
