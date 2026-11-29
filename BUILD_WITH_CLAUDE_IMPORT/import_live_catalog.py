#!/usr/bin/env python3
"""Import public Build with Claude catalog metadata through its site's list routes.

Routes are taken from the upstream web-ui source:
  GET /api/plugins/marketplaces?type=plugin|skill
  GET /api/plugins/list?type=plugin|skill&marketplaceId=...&limit=100&offset=...
  GET /api/mcp-servers/list?limit=100&offset=...

This imports metadata only. It never executes or downloads third-party code.
"""
from __future__ import annotations

import http.client
import json
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://buildwithclaude.com"
OUT = Path("catalog/buildwithclaude-live")
LIMIT = 100
TARGETS = {"plugins": 28000, "skills": 7000, "mcp_servers": 6000}
DELAY_SECONDS = 0.5
TIMEOUT_SECONDS = 60
MAX_ATTEMPTS = 8
USER_AGENT = "NOVA-BuildWithClaude-MetadataImporter/1.1"


def get_json(path: str, params: dict | None = None):
    url = BASE + path
    if params:
        url += "?" + urlencode(params)
    last_error = None
    for attempt in range(MAX_ATTEMPTS):
        try:
            req = Request(url, headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
                "Accept-Encoding": "identity",
                "Connection": "close",
            })
            # Read the complete response inside the retry scope. Mobile networks
            # can abort a chunked HTTPS response after headers have arrived.
            with urlopen(req, timeout=TIMEOUT_SECONDS) as response:
                raw = response.read()
                status = response.status
            payload = json.loads(raw.decode("utf-8"))
            return payload, status
        except HTTPError as exc:
            last_error = exc
            if exc.code not in (408, 425, 429, 500, 502, 503, 504):
                raise
            retry_after = exc.headers.get("Retry-After")
            try:
                wait = min(float(retry_after), 60) if retry_after else min(2 ** attempt, 30)
            except (TypeError, ValueError):
                wait = min(2 ** attempt, 30)
        except (
            URLError, TimeoutError, ConnectionError, OSError,
            http.client.IncompleteRead, http.client.RemoteDisconnected,
            json.JSONDecodeError,
        ) as exc:
            last_error = exc
            wait = min(2 ** attempt, 30)

        if attempt + 1 < MAX_ATTEMPTS:
            print(
                f"Temporary network/response error ({attempt + 1}/{MAX_ATTEMPTS}) "
                f"for {path}; retrying in {wait}s: {last_error}",
                flush=True,
            )
            time.sleep(wait)

    raise RuntimeError(
        f"Request failed after {MAX_ATTEMPTS} attempts: {url}: {last_error}"
    )


def load_existing(path: Path):
    records = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                    key = stable_key(item)
                    records[key] = item
                except (json.JSONDecodeError, TypeError):
                    continue
    return records


def stable_key(item: dict) -> str:
    """Build a catalog identity without collapsing same-slug skills from different repos.

    Slugs are not globally unique: skills.sh and community marketplaces commonly
    reuse names such as 'review', 'commit', or 'deploy'. Prefer the source ID or
    namespace, then combine repository/marketplace identity with the slug.
    """
    record_type = str(item.get("record_type") or item.get("type") or "").lower()
    value = item.get("id")
    if value:
        return f"{record_type}:id:{value}"

    namespace = item.get("namespace")
    if namespace:
        return f"{record_type}:namespace:{str(namespace).strip().lower()}"

    slug = item.get("slug")
    repository = item.get("repository") or item.get("repo") or item.get("source")
    marketplace_id = item.get("marketplaceId") or item.get("catalog_marketplace_id")
    marketplace_name = item.get("marketplaceName") or item.get("catalog_marketplace_name")

    if slug and repository:
        return f"{record_type}:repo:{str(repository).strip().lower()}:slug:{str(slug).strip().lower()}"
    if slug and marketplace_id:
        return f"{record_type}:marketplace:{str(marketplace_id).strip().lower()}:slug:{str(slug).strip().lower()}"
    if slug and marketplace_name:
        return f"{record_type}:marketplace-name:{str(marketplace_name).strip().lower()}:slug:{str(slug).strip().lower()}"

    return "|".join(str(item.get(k) or "") for k in (
        "type", "record_type", "marketplaceId", "marketplaceName",
        "namespace", "name", "repository", "slug"
    )).strip().lower()


def write_jsonl(path: Path, records: dict):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        for item in records.values():
            handle.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")
    tmp.replace(path)


def save_report(report: dict):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "import-report.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def import_plugin_type(label: str, api_type: str, target: int, report: dict):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{label}.jsonl"
    records = load_existing(path)
    details = report["sources"][label]
    if len(records) >= target:
        details.update({"imported": len(records), "target_reached": True, "resumed_existing": True})
        return records

    payload, _ = get_json("/api/plugins/marketplaces", {"type": api_type})
    marketplaces = payload.get("marketplaces", [])
    details["marketplaces_seen"] = len(marketplaces)
    details.setdefault("marketplace_errors", [])
    details.setdefault("truncated_marketplaces", [])

    for marketplace in marketplaces:
        if len(records) >= target:
            break
        marketplace_id = marketplace.get("id")
        if not marketplace_id:
            continue
        offset = 0
        expected_total = int(marketplace.get("pluginCount") or 0)
        while len(records) < target:
            params = {
                "type": api_type,
                "marketplaceId": marketplace_id,
                "limit": LIMIT,
                "offset": offset,
                "sort": "name",
            }
            try:
                response, _ = get_json("/api/plugins/list", params)
            except Exception as exc:
                details["marketplace_errors"].append({
                    "marketplace": marketplace.get("displayName") or marketplace_id,
                    "offset": offset, "error": str(exc)
                })
                save_report(report)
                break
            items = response.get("plugins", [])
            for item in items:
                item = dict(item)
                item["record_type"] = label
                item["catalog_source"] = BASE
                item["catalog_marketplace_id"] = marketplace_id
                item["content_mode"] = "metadata_only"
                records[stable_key(item)] = item
            write_jsonl(path, records)
            details["imported"] = len(records)
            details["target_reached"] = len(records) >= target
            details["last_marketplace"] = marketplace.get("displayName") or marketplace_id
            details["last_offset"] = offset
            save_report(report)

            if not items or not response.get("hasMore", False):
                break
            offset += len(items)
            # The upstream plugin DB helper caps its database fetch at 1,000
            # rows before applying offset. A single marketplace beyond this
            # point needs a supported alternate export/search partition.
            if offset >= 1000 and expected_total > offset:
                details["truncated_marketplaces"].append({
                    "marketplace": marketplace.get("displayName") or marketplace_id,
                    "reported_count": expected_total,
                    "retrieved_from_marketplace": offset,
                    "reason": "upstream list helper caps its underlying query at 1000 rows"
                })
                break
            time.sleep(DELAY_SECONDS)

    details["imported"] = len(records)
    details["target_reached"] = len(records) >= target
    details["unique_key_count"] = len(records)
    write_jsonl(path, records)
    save_report(report)
    return records


def import_mcp(target: int, report: dict):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "mcp_servers.jsonl"
    records = load_existing(path)
    details = report["sources"]["mcp_servers"]
    # Resume from the last confirmed page. Re-fetch the last page after a
    # restart so a process interruption cannot silently skip records.
    previous_offset = details.get("last_offset")
    offset = max(0, int(previous_offset) if previous_offset is not None else 0)
    if previous_offset is not None:
        offset = max(0, offset)
    while len(records) < target:
        response, _ = get_json("/api/mcp-servers/list", {
            "limit": LIMIT, "offset": offset, "sort": "name"
        })
        items = response.get("servers", [])
        for item in items:
            item = dict(item)
            item["record_type"] = "mcp_server"
            item["catalog_source"] = BASE
            item["content_mode"] = "metadata_only"
            records[stable_key(item)] = item
        write_jsonl(path, records)
        details.update({
            "imported": len(records),
            "reported_total": response.get("total"),
            "target_reached": len(records) >= target,
            "last_offset": offset,
        })
        save_report(report)
        if not items or not response.get("hasMore", False):
            break
        offset += len(items)
        time.sleep(DELAY_SECONDS)
    details["imported"] = len(records)
    details["target_reached"] = len(records) >= target
    details["unique_key_count"] = len(records)
    write_jsonl(path, records)
    save_report(report)
    return records


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    report = {
        "source": BASE,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "method": "public_site_list_routes_defined_in_upstream_web_ui_source",
        "mode": "metadata_only",
        "targets": TARGETS,
        "sources": {
            "plugins": {"endpoint": "/api/plugins/list"},
            "skills": {"endpoint": "/api/plugins/list?type=skill"},
            "mcp_servers": {"endpoint": "/api/mcp-servers/list"},
        },
        "safety": {
            "executed_imported_code": False,
            "downloaded_third_party_source_code": False,
            "secrets_requested": False,
            "license_verified_for_every_record": False,
            "note": "Metadata only. Verify individual project licenses before downloading or redistributing code."
        },
        "limitations": [
            "The plugin list implementation in the inspected upstream source fetches at most 1,000 database rows per filtered query before applying offset. This importer partitions plugins and skills by marketplace and records any marketplace that hits this ceiling.",
            "The live website's headline totals can change while importing.",
            "A target is reached only when that many unique records are written to the JSONL file.",
            "Transient HTTPS disconnects and incomplete chunked responses are retried up to eight times with exponential backoff."
        ],
    }

    plugin_records = import_plugin_type("plugins", "plugin", TARGETS["plugins"], report)
    report["sources"]["plugins"]["imported"] = len(plugin_records)
    save_report(report)

    skill_records = import_plugin_type("skills", "skill", TARGETS["skills"], report)
    report["sources"]["skills"]["imported"] = len(skill_records)
    save_report(report)

    mcp_records = import_mcp(TARGETS["mcp_servers"], report)
    report["sources"]["mcp_servers"]["imported"] = len(mcp_records)
    save_report(report)

    report["completed_at_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    report["all_targets_reached"] = all(
        report["sources"][name].get("target_reached", False)
        for name in TARGETS
    )
    save_report(report)
    print("Import report:", OUT / "import-report.json")
    for name in TARGETS:
        details = report["sources"][name]
        print(f"{name}: {details.get('imported', 0)} / {TARGETS[name]} (target_reached={details.get('target_reached', False)})")


if __name__ == "__main__":
    main()
