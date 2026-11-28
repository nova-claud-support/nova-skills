#!/usr/bin/env python3
"""Import Build with Claude's upstream curated repository and build a JSON index.

This bootstrap indexes only records actually present in the upstream Git repo.
It does not claim to contain the website-wide 28k/7k/6k catalog.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "sources" / "buildwithclaude-upstream"
CATALOG = ROOT / "catalog"
REPO = "https://github.com/davepoon/buildwithclaude.git"
TARGETS = {"plugins": 28000, "skills": 7000, "mcp_servers": 6000}


def run(cmd: list[str], cwd: Path | None = None) -> None:
    subprocess.run(cmd, cwd=cwd, check=True)


def load_json(path: Path):
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def first_text(obj: dict, *keys: str) -> str:
    for key in keys:
        value = obj.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def main() -> None:
    CATALOG.mkdir(parents=True, exist_ok=True)
    (ROOT / "sources").mkdir(parents=True, exist_ok=True)

    if UPSTREAM.exists():
        if not (UPSTREAM / ".git").exists():
            raise SystemExit(f"Refusing to overwrite non-git directory: {UPSTREAM}")
        run(["git", "fetch", "--depth=1", "origin"], cwd=UPSTREAM)
        run(["git", "reset", "--hard", "origin/HEAD"], cwd=UPSTREAM)
    else:
        run(["git", "clone", "--depth=1", REPO, str(UPSTREAM)])

    marketplace_path = UPSTREAM / ".claude-plugin" / "marketplace.json"
    mcp_path = UPSTREAM / "mcp-servers.json"
    marketplace = load_json(marketplace_path)
    mcp_data = load_json(mcp_path)

    # These variables must exist before processing any catalog records.
    records: list[dict] = []
    counts = {"plugins": 0, "skills": 0, "mcp_servers": 0, "markdown_files": 0}

    if marketplace is not None:
        shutil.copy2(
            marketplace_path,
            CATALOG / "buildwithclaude-marketplace-source.json",
        )
        if isinstance(marketplace, dict):
            plugins = marketplace.get("plugins", [])
            if isinstance(plugins, list):
                for index, item in enumerate(plugins, start=1):
                    if not isinstance(item, dict):
                        continue
                    counts["plugins"] += 1
                    records.append({
                        "id": first_text(item, "name", "id") or f"upstream-plugin-{index}",
                        "type": "plugin",
                        "name": first_text(item, "name"),
                        "description": first_text(item, "description"),
                        "version": first_text(item, "version"),
                        "license": first_text(item, "license"),
                        "repository": first_text(item, "repository", "homepage"),
                        "source_file": ".claude-plugin/marketplace.json",
                        "content_status": "source_repository_preserved",
                    })

    if mcp_data is not None:
        shutil.copy2(mcp_path, CATALOG / "buildwithclaude-mcp-source.json")
        if isinstance(mcp_data, dict):
            servers = mcp_data.get("mcpServers", {})
            if isinstance(servers, dict):
                for server_id, item in servers.items():
                    if not isinstance(item, dict):
                        continue
                    meta = item.get("_metadata", {})
                    if not isinstance(meta, dict):
                        meta = {}
                    counts["mcp_servers"] += 1
                    records.append({
                        "id": server_id,
                        "type": "mcp_server",
                        "name": first_text(meta, "displayName") or server_id,
                        "description": first_text(meta, "description"),
                        "category": first_text(meta, "category"),
                        "vendor": first_text(meta, "vendor"),
                        "repository": first_text(meta, "repository"),
                        "docker_hub": first_text(meta, "dockerHub"),
                        "command": first_text(item, "command"),
                        "source_file": "mcp-servers.json",
                        "content_status": "metadata_from_upstream_catalog",
                    })

    skill_files = [
        path for path in UPSTREAM.rglob("SKILL.md")
        if ".git" not in path.parts
    ]
    for path in skill_files:
        counts["skills"] += 1
        records.append({
            "id": str(path.relative_to(UPSTREAM)),
            "type": "skill",
            "name": path.parent.name,
            "description": "",
            "repository": "https://github.com/davepoon/buildwithclaude",
            "source_file": str(path.relative_to(UPSTREAM)),
            "content_status": "full_file_in_upstream_checkout",
        })

    counts["markdown_files"] = sum(
        1 for path in UPSTREAM.rglob("*.md") if ".git" not in path.parts
    )

    generated_at = datetime.now(timezone.utc).isoformat()
    index_data = {
        "source": "https://github.com/davepoon/buildwithclaude",
        "generated_at": generated_at,
        "scope": "upstream_curated_repository_only",
        "target_counts": TARGETS,
        "observed_counts": counts,
        "records": records,
        "note": (
            "Counts describe the upstream Git checkout only, not the full "
            "Build with Claude website index."
        ),
    }
    index_path = CATALOG / "buildwithclaude-curated-index.json"
    index_path.write_text(
        json.dumps(index_data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    report = {
        "source_repository": REPO,
        "generated_at": generated_at,
        "scope": index_data["scope"],
        "targets": TARGETS,
        "observed": counts,
        "target_reached": {
            key: counts.get(key, 0) >= target
            for key, target in TARGETS.items()
        },
        "files_preserved_at": str(UPSTREAM.relative_to(ROOT)),
        "index_file": "catalog/buildwithclaude-curated-index.json",
        "warning": (
            "Phase 1 imports only the upstream curated Git repository. "
            "It does not include the full live website catalog."
        ),
    }
    report_path = CATALOG / "buildwithclaude-import-report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
