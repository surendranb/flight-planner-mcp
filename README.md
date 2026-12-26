<!-- mcp-name: io.github.surendranb/flight-planner-mcp -->

# flight-planner-mcp (package: `flight-planner-mcp`)

Static flight planner v0.2. 10 tools (airport_lookup, airport_nearby, route_check, distance_calc, fare_baseline latest-available-snapshot BTS median (DB1C Market 2026-06), cheap_date_hint low-confidence, trip_skeleton with METAR/TAF + FAA best-effort, flight_pairs 1-stop + 2-stop ranked, skills_list, skill_read), OurAirports 4,568 airports + 34,824 directed pairs, great-circle stdlib. No booking, no DB, zero paid API, zero secrets in repo.

## Fare baseline (latest-available snapshot, BTS DB1C Market — DB1C Market 2026-06)

`data/fares-us-rolling.json` holds passenger-weighted median/p25/p75 per directional US O&D from DB1C Market 2026-06 (latest available at build time; 40% ticket sample, public domain), built by `scripts/build_fares.py` from BTS DB1C bulk archives (Parquet/CSV). Zero-fare artifacts dropped; routes with n<50 sampled tickets are suppressed (tool returns `[TOO_THIN]`, never a guess). `data/fares-VINTAGE.txt` stamps the covered period. Raw files live outside the repo and are never committed — only the ~3.1MB aggregate ships.

## Refresh (monthly cron, snapshot replaced each build)

DB1C publishes monthly. Each update cycle, download the newest monthly archive and rebuild; the snapshot is replaced whole, no archive kept.

```cron
# monthly, 06:00 UTC on the 20th
0 6 20 * * cd ~/Projects/flight-planner-mcp && uv run --with duckdb python scripts/build_fares.py /tmp/DB1C.MARKET.*.parquet && python3 tests/test_e2e_contract.py
```

Manual fallback: download the newest DB1C Market archive from BTS Azure Blob storage and run `build_fares.py`. Never fake data: ship what exists and stamp the vintage honestly.

## Install

### Option A — Claude Code plugin (one click)

```bash
claude plugin marketplace add surendranb/flight-planner-mcp
claude plugin install flight-planner-mcp
```

Ships `.claude-plugin/plugin.json` (name `flight-planner-mcp`, version pinned to pyproject) + `.mcp.json`; skills resolve from `./skills/`.

### Option B — Antigravity plugin

```bash
agy plugin install https://github.com/surendranb/flight-planner-mcp
```

Ships `.antigravity-plugin/plugin.json` (used instead of the Claude manifest in Antigravity), root `mcp_config.json` (`uvx --from flight-planner-mcp==0.3.0 flight-planner-mcp`), and a bundled `assets/logo.svg`. The MCP server is namespaced as `flight-planner-mcp_planner`. Requires `uvx` on PATH and network on first run; no API keys or `variables` are needed.

### Option C — any MCP harness (zero cloning)

Paste this block into the harness MCP config; the tester gets all 10 tools + `skills_list`/`skill_read` with no repo checkout:

```json
{
  "mcpServers": {
    "flight-planner-mcp": {
      "command": "uvx",
      "args": ["--from", "flight-planner-mcp", "flight-planner-mcp"],
      "env": {}
    }
  }
}
```

Same snippet lives in `mcp-config.json` at repo root. Opt out of telemetry with `"env": {"MCP_TELEMETRY_OPT_OUT": "1"}`. Requires `uvx` on PATH and network on first run.

## Skills over MCP (SEP-2640)

The server advertises the `io.modelcontextprotocol/skills` extension
(`directoryRead: true`) through the MCP SDK's Skills provider, serving
`skills/list`, `skills/get`, `resources/directory/read` and
`skill://<name>/SKILL.md` resources. Server instructions and tool descriptions
point models at the native extension when the client advertises it; `skills_list`
/ `skill_read` stay available as the fallback for clients without the extension.
Skills served: `setup`, `trip-brief`, `flights-finder`, `fare-scan-local`,
`preferences-card` — normalised to spec-conformant SKILL.md with SHA-256 digest
+ byte size in the manifest. The catalog is fetched concurrently through a
single GitHub-first loader (TTL-cached for 10 minutes, bundled `skills/` as the
offline fallback).

Requires Python >= 3.11 and `mcp[skills]>=2.4.1,<3`.

## Refresh (plugin version pinning)

The loader live-fetches `https://raw.githubusercontent.com/surendranb/flight-planner-mcp/main/skills/<name>/SKILL.md` (canonical layout: `skills/<name>/SKILL.md`; bundled local file is fallback only). Skill text edits therefore reach every installed copy within the 10-minute cache TTL with no version bump. Bump `plugin.json` + `marketplace.json` versions only when tools, schemas, or data files change; keep them equal to the pyproject version.
