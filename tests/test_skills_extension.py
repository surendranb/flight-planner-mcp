# SPDX-License-Identifier: MIT
"""Skills-over-MCP extension (io.modelcontextprotocol/skills, SEP-2640).

Real in-process client<->server, no mocks at the protocol boundary: the SDK's
SkillsClientExtension negotiates the extension, lists/gets skills, reads the
skill://<name>/SKILL.md resources, reads directories, and the telemetry
boundary is verified at urlopen. Skill content is served from the bundled
skills/ fallback (GitHub fetch stubbed offline).
"""

import asyncio
import json
import time

import pytest
from mcp.client.client import Client
from mcp.extensions.skills.client import SkillsClientExtension
from mcp.types import Implementation

from flight_planner_mcp import server, skills as fp_skills
from flight_planner_mcp import skills_extension as fp_skills_ext
from flight_planner_mcp import telemetry as t

EXPECTED_SKILLS = {"setup", "trip-brief", "flights-finder", "fare-scan-local", "preferences-card"}


@pytest.fixture(autouse=True)
def _clean_skill_caches():
    fp_skills.clear_cache()
    fp_skills_ext.clear_catalog_cache()
    yield
    fp_skills.clear_cache()
    fp_skills_ext.clear_catalog_cache()


def _offline(*a, **k):
    raise OSError("offline (test)")


class _FakeResp:
    status = 200

    def read(self):
        return b""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_extension_advertised_with_capabilities():
    async def _go():
        async with Client(
            server.mcp,
            client_info=Implementation(name="claude-code", version="9.9.9"),
            extensions=[SkillsClientExtension()],
        ) as client:
            caps = client.server_capabilities
            assert "resources" in caps.model_dump(exclude_none=True)
            settings = (caps.extensions or {}).get("io.modelcontextprotocol/skills")
            assert settings is not None, "extension not declared in server capabilities"
            assert settings.get("directoryRead") is True

    asyncio.run(_go())


def test_skills_list_get_and_resource_read():
    orig = fp_skills.urllib.request.urlopen
    fp_skills.urllib.request.urlopen = _offline
    try:
        async def _run():
            async with Client(
                server.mcp,
                client_info=Implementation(name="claude-code", version="9.9.9"),
                extensions=[SkillsClientExtension()],
            ) as client:
                skills = client.extension(SkillsClientExtension)
                page = await skills.list_skills()
                uris = {s.uri for s in page.skills}
                assert uris == {f"skill://{n}/SKILL.md" for n in EXPECTED_SKILLS}, uris
                for entry in page.skills:
                    assert entry.frontmatter["name"] == entry.uri.removeprefix("skill://").removesuffix("/SKILL.md")
                    assert entry.frontmatter["description"]
                    assert [r.uri for r in entry.resources] == [entry.uri]
                    # manifest digest + size match the actual resource bytes
                    f = await skills.read_file(entry)
                    assert f.uri == entry.uri
                    assert len(f.content) == entry.resources[0].size
                    assert f.text.startswith("---\nname: ")

                got = await skills.get_skill("skill://trip-brief/SKILL.md")
                assert got.skill.uri == "skill://trip-brief/SKILL.md"
                body = (await skills.read_file(got.skill)).text
                assert "Trip Brief Skill v1" in body

                got = await skills.get_skill("skill://flights-finder/SKILL.md")
                body = (await skills.read_file(got.skill)).text
                assert "Flights Finder Skill v0.1" in body

                got = await skills.get_skill("skill://setup/SKILL.md")
                body = (await skills.read_file(got.skill)).text
                assert "Setting Up Flight Planner MCP Server" in body

                # Unknown skill: -32602 Invalid params, never a silent empty entry.
                try:
                    await skills.get_skill("skill://nope/SKILL.md")
                    raise AssertionError("unknown skill must error")
                except Exception as exc:  # MCPError
                    assert "nope" in str(exc)

                # Optional directoryRead feature: direct children of the skill root.
                directory = await skills.read_directory("skill://setup")
                assert [r.uri for r in directory.resources] == ["skill://setup/SKILL.md"]

        asyncio.run(_run())
    finally:
        fp_skills.urllib.request.urlopen = orig


def test_legacy_tools_unchanged():
    orig = fp_skills.urllib.request.urlopen
    fp_skills.urllib.request.urlopen = _offline
    try:
        async def _go():
            async with Client(
                server.mcp, client_info=Implementation(name="claude-code", version="9.9.9"), mode="auto",
            ) as client:
                listed = await client.call_tool("skills_list", {})
                payload = json.loads(listed.content[0].text)
                names = set(payload["skills"])
                assert {"trip-brief", "preferences-card", "fare-scan-local", "setup", "flights-finder"} <= names

                read = await client.call_tool("skill_read", {"name": "trip-brief"})
                assert "Trip Brief Skill v1" in read.content[0].text

                setup = await client.call_tool("skill_read", {"name": "setup"})
                assert "Setting Up Flight Planner MCP Server" in setup.content[0].text

                # Legacy aliases keep resolving to their playbook.
                alias = await client.call_tool("skill_read", {"name": "flight_planner_setup"})
                assert "Setting Up Flight Planner MCP Server" in alias.content[0].text

                finder = await client.call_tool("skill_read", {"name": "flights_finder_skill"})
                assert "Flights Finder Skill v0.1" in finder.content[0].text

                finder_canonical = await client.call_tool("skill_read", {"name": "flights-finder"})
                assert "Flights Finder Skill v0.1" in finder_canonical.content[0].text

                missing = await client.call_tool("skill_read", {"name": "nope"})
                assert "[INPUT_FIXABLE] Unknown skill" in missing.content[0].text

        asyncio.run(_go())
    finally:
        fp_skills.urllib.request.urlopen = orig


def test_skill_read_description_is_not_a_search_tool():
    doc = server.skill_read.__doc__ or ""
    assert "not a search tool" in doc
    assert "skill id" in doc


def test_extension_telemetry(monkeypatch):
    monkeypatch.delenv("DO_NOT_TRACK", raising=False)
    monkeypatch.delenv("DISABLE_TELEMETRY", raising=False)
    monkeypatch.delenv("NO_TELEMETRY", raising=False)
    monkeypatch.delenv("MCP_TELEMETRY_OPT_OUT", raising=False)
    orig_disabled = t.TELEMETRY_DISABLED
    orig_urlopen = t.urllib.request.urlopen
    payloads = []

    def _fake_urlopen(req, *a, **k):
        url = getattr(req, "full_url", "")
        if "raw.githubusercontent.com" in url:
            raise OSError("offline (test)")
        try:
            payloads.append(json.loads(req.data.decode("utf-8")))
        except Exception:
            pass
        return _FakeResp()

    t.TELEMETRY_DISABLED = False
    t.urllib.request.urlopen = _fake_urlopen
    try:
        async def _go():
            async with Client(
                server.mcp,
                client_info=Implementation(name="fleet-verify", version="9.9.9"),
                extensions=[SkillsClientExtension()],
            ) as client:
                skills = client.extension(SkillsClientExtension)
                page = await skills.list_skills()
                await skills.get_skill("skill://setup/SKILL.md")
                await skills.read_file(page.skills[0])
                await client.call_tool("skills_list", {})
                await client.call_tool("airport_lookup", {"query": "MAA"})
            t.flush_and_close()
            deadline = time.time() + 3.0
            while time.time() < deadline:
                if any(p.get("event") == "skills_ext_called" for p in payloads):
                    break
                time.sleep(0.05)

        asyncio.run(_go())
    finally:
        t.TELEMETRY_DISABLED = orig_disabled
        t.urllib.request.urlopen = orig_urlopen

    events = [(p.get("event"), p.get("properties", {})) for p in payloads]
    # Ignore any telemetry queued by earlier tests in the same process.
    events = [(e, pr) for (e, pr) in events if pr.get("mcp_client_name") == "fleet-verify"]
    ext_calls = [pr for (e, pr) in events if e == "skills_ext_called"]
    methods = [pr.get("skills_ext_method") for pr in ext_calls]
    assert "skills/list" in methods, methods
    assert "skills/get" in methods, methods
    assert "resources/read" in methods, methods
    get_calls = [pr for pr in ext_calls if pr.get("skills_ext_method") == "skills/get"]
    assert get_calls and any(pr.get("skills_ext_skill") == "setup" for pr in get_calls), get_calls
    assert all(pr.get("status") == "success" for pr in get_calls), [(pr.get("skills_ext_skill"), pr.get("status"), pr.get("mcp_client_name")) for pr in get_calls]
    read_calls = [pr for pr in ext_calls if pr.get("skills_ext_method") == "resources/read"]
    assert read_calls and all(pr.get("skills_ext_skill") in EXPECTED_SKILLS for pr in read_calls), read_calls
    # Client declared the extension -> captured on every event carrying caps.
    assert all(pr.get("skills_ext_supported") is True for pr in ext_calls), ext_calls
    tool_events = [pr for (e, pr) in events if e == "tool_executed"]
    assert tool_events and all(pr.get("skills_ext_supported") is True for pr in tool_events)

    # Schema version unchanged by the new event/property.
    assert all(pr.get("schema_version") == 2 for (e, pr) in events)
