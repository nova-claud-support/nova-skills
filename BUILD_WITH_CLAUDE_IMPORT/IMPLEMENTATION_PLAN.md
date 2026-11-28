# Build with Claude → NOVA import plan

## Approved scope

- Import mode: **both** — preserve available source files and build a searchable metadata index.
- Requested targets: **28,000 plugins, 7,000 skills, 6,000 MCP servers**.
- Destination: `nova-claud-support/nova-skills`, branch `main`.

## Important source limitation

The public Build with Claude website currently displays approximately 36,642 plugins, 10,090 skills, and 8,484 MCP servers. These are live website index counts, not a downloadable archive guarantee. The upstream GitHub repository `davepoon/buildwithclaude` is a much smaller curated package; its README describes 51 plugins and 26 skills, and its marketplace metadata describes 117 agents, 174 commands, 28 hooks, and 199 MCP servers. Therefore, cloning that repository alone cannot satisfy the requested 28k/7k/6k targets.

Phase 1 below safely imports the complete upstream Git repository and builds a local index from the JSON catalogs it actually contains. It records the observed counts and does **not** fabricate records or claim that the target has been reached. Phase 2 requires identifying and validating the website's public catalog API/export or supported pagination before bulk acquisition. Do not scrape undocumented endpoints blindly.

## Data layout

```
BUILD_WITH_CLAUDE_IMPORT/
  IMPLEMENTATION_PLAN.md
  import_buildwithclaude.py
sources/
  buildwithclaude-upstream/        # full upstream Git checkout
catalog/
  buildwithclaude-curated-index.json
  buildwithclaude-import-report.json
```

The upstream checkout preserves original files, directory structure, and license notices. The generated JSON index is derived metadata and points back to each upstream record/source. Do not merge third-party skill/plugin code into NOVA's own code or remove individual licenses.

## Execution phases

1. **Bootstrap (included):** clone/update upstream; preserve all its files; parse `.claude-plugin/marketplace.json` and `mcp-servers.json`; index records; produce a report.
2. **Discover the live catalog export:** inspect documented/public network requests or ask the site maintainer for a bulk export/API. Record endpoint, pagination, schema, rate limits, and attribution requirements in a separate note before enabling bulk mode.
3. **Acquire to target:** request at most 28,000 plugin, 7,000 skill, and 6,000 MCP records; deduplicate by stable source ID/repository/path; save metadata for every item.
4. **Fetch full content:** download only publicly accessible files/repositories, respecting each project's license, rate limits, and source terms. If source content cannot be fetched or redistribution is not permitted, keep metadata and the original source reference only.
5. **Validate:** compare unique counts to targets; check required fields, broken source references, license presence, duplicates, unsafe install instructions, and secrets. Never execute imported scripts or MCP servers during import.
6. **Publish:** commit in batches. Keep large third-party content separate from NOVA code. Use Git LFS or release assets only if repository size makes ordinary Git impractical.

## Acceptance criteria

- Target counts are verified from unique records, not inferred from website headline counts.
- Every item has a stable ID, type, title/name, description when available, source repository/page, and license/status when available.
- Each record indicates whether full content was imported or metadata-only.
- No API keys, tokens, private keys, or other secrets are committed.
- No third-party license or attribution file is deleted.
- The report clearly distinguishes imported totals from requested targets.

## Current status

Phase 1 bootstrap is ready. Phase 2 is **not yet implemented** because the public pages inspected expose live totals and paginated listings, but no verified bulk-export endpoint was established in this import preparation. The current upstream GitHub repository is not the full live catalog.


## Phase 2 discovery update — 2026-11-28

The live public pages were inspected directly:

- `/plugins` reports **36,642** plugins.
- `/skills` reports **10,090** skills.
- `/mcp-servers` reports **8,484** MCP servers.
- Each listing page exposes a search box and an "All Sources" total. The homepage reports the same approximate totals.
- The site README describes the project as a discovery platform indexing community contributions; the upstream curated repository is not the whole site catalog.

These totals confirm that the requested targets fit within the current visible catalog counts, but totals alone do not prove that every record can be exported or that full source code can be redistributed.

A discovery-only utility has now been added:

`BUILD_WITH_CLAUDE_IMPORT/discover_buildwithclaude_catalog.py`

It fetches only the public homepage and three listing pages, then inspects linked public JavaScript assets for candidate route strings. It writes `catalog/buildwithclaude-web-discovery.json`. It deliberately does **not** call any discovered API route, does not authenticate, and does not download catalog records. This is a safe reconnaissance step, not a scraper.

### Next validation gate

After running the discovery utility, inspect the report for documented or clearly supported data interfaces. Before any bulk request, verify:
1. the endpoint is public and intended for catalog access;
2. pagination/cursors and stable record identifiers;
3. rate limits and robots/terms constraints;
4. what fields are available for plugin, skill, and MCP records;
5. whether source content is separately licensed for redistribution.

If no supported bulk interface is evident, use the site's supported UI pagination or request an export from the maintainer rather than guessing undocumented endpoints. Keep metadata-only as the fallback for records whose code/license cannot be verified.


## Phase 2 implementation — public metadata list routes

The upstream web application source contains explicit Next.js GET handlers and client calls for the live catalog. The following routes are defined in the public upstream repository:

- `GET /api/plugins/marketplaces?type=plugin|skill` — marketplace partitions and per-type counts.
- `GET /api/plugins/list?type=plugin|skill&marketplaceId=...&limit=...&offset=...` — filtered, paginated plugin/skill metadata.
- `GET /api/mcp-servers/list?limit=...&offset=...` — paginated MCP server metadata.

Relevant source files:
- `web-ui/app/api/plugins/marketplaces/route.ts`
- `web-ui/app/api/plugins/list/route.ts`
- `web-ui/app/api/mcp-servers/list/route.ts`
- `web-ui/lib/plugin-db-server.ts`
- `web-ui/lib/mcp-server-db.ts`

A metadata-only importer is now available at:

`BUILD_WITH_CLAUDE_IMPORT/import_live_catalog.py`

It partitions plugin and skill requests by marketplace, pages the MCP list, writes resumable JSONL files under `catalog/buildwithclaude-live/`, and writes `import-report.json`. It preserves source fields, labels every row as metadata-only, retries transient errors, and never downloads or executes third-party code.

### Important pagination limitation

The inspected `getPluginsPaginated` database path in `web-ui/lib/plugin-db-server.ts` applies an underlying database limit of 1,000 rows before slicing by offset. The importer therefore partitions by marketplace and records any marketplace that exceeds this ceiling. This is an implementation limitation in the source code, not a claim that all records have been acquired. MCP pagination uses database `.limit(limit).offset(offset)` and does not show the same 1,000-row cap in the inspected function.

### Run

```bash
python BUILD_WITH_CLAUDE_IMPORT/import_live_catalog.py
```

Outputs:
- `catalog/buildwithclaude-live/plugins.jsonl`
- `catalog/buildwithclaude-live/skills.jsonl`
- `catalog/buildwithclaude-live/mcp_servers.jsonl`
- `catalog/buildwithclaude-live/import-report.json`

The importer stops each category at its requested target, or when the public endpoint reports no more records. A target is marked reached only after enough unique records have been written. The website totals are dynamic and may change during the run.

### Full source files remain a separate phase

This importer deliberately retrieves metadata only. A repository URL, a skill download route, or a plugin's install command does not establish permission to redistribute its code. Full content acquisition must be a separate, license-aware process with attribution and secret scanning.
