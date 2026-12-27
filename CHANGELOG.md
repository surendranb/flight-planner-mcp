# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.1] - 2026-12-27

### Fixed
- Skills catalog: `skills/list` no longer blocks on one sequential GitHub fetch per skill. The catalog is fetched concurrently (bounded worker pool) and cached, so repeated `skills/list` and `skills/get` calls are instant; the bundled `skills/` directory remains the offline fallback when GitHub fails or is slow.
- Server instructions and the `skills_list` / `skill_read` tool descriptions now prefer the native Skills extension (`io.modelcontextprotocol/skills`: `skills/list` then `skill://<name>/SKILL.md`) when the client advertises it, and describe the legacy tools as the fallback.
- One canonical skill layout (`skills/<name>/SKILL.md`) and one loader shared by the extension, the `skill://` resources and `skill_read`; removed the duplicate flat `skills/<name>.md` copies.

## [0.3.0] - 2026-12-25

### Added
- Skills over MCP extension (`io.modelcontextprotocol/skills`) with telemetry, plus Antigravity plugin packaging.
