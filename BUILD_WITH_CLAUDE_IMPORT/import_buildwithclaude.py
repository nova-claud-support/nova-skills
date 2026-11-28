#!/usr/bin/env python3
"""Import the Build with Claude upstream repository and index its curated JSON catalogs.

This is phase 1 only. It deliberately does not pretend the curated Git repository
contains the full website's 28k/7k/6k live catalog.
"""
from __future__ import annotations
import json
import shutil
import subprocess
from pathlib import Path
from datetime import datetime, timezone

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
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def walk_records(obj, path="$"):
    """Yield dict records recursively, preserving their JSON path."""
    if isinstance(obj, dict):
        yield path, obj
        for key, value in obj.items():
            yield from walk_records(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            yield from walk_records(value, f"{path}[{i}]")


def first_text(obj, *keys):
    for key in keys:
        value = obj.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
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

    # Preserve exact source catalogs in the generated catalog directory too.
    if marketplace is not None:
        shutil.copy2(marketplace_path, CATALOG / "buildwithclaude-marketplace-source.json")
    if mcp_data is not None:
        shutil.copy2(mcp_path, CATALOG / "buildwithclaude-mcp-source.json")

    records = []
    counts = {"plugins": 0, "skills": 0, "mcp_servers": 0, "markdown_files": 0}

    if isinstance(marketplace, dict):
        plugins = marketplace.get("plugins", [])
        if isinstance(plugins, list):
            for i, item in enumerate(plugins):
                if not isinstance(item, dict):
                    continue
                counts["plugins"] += 1
                records.append({
                    "id": first_text(item, "name", "id") or f"upstream-plugin-{i+1}",
                    "type": "plugin",
                    "name": first_text(item, "name"),
                    "description": first_text(item, "description"),
                    "version": first_text(item, "version"),
                    "license": first_text(item, "license"),
                    "repository": first_text(item, "repository", "homepage"),
                    "source_file": ".claude-plugin/marketplace.json",
                    "content_status": "source_repository_preserved",
                })

    # Count skill documents present in the upstream checkout; do not infer
    # website-wide skill totals from the number of plugin bundles.
    for p in UPSTREAM.rglob("SKILL.md"):
        if ".git" not in p.parts:
            counts["skills"] += 1
            records.append({
                "id": str(p.relative_to(UPSTREAM)),
                "type": "skill",
                "name": p.parent.name,
                "description": "",
                "repository": "https://github.com/davepoon/buildwithclaude",
                "source_file": str(p.relative_to(UPSTREAM)),
                "content_status": "full_file_in_upstream_checkout",
            })

    if mcp_data is not None:
        # The upstream file's exact schema may evolve; index likely server-like
        # objects without making assumptions about every nested field.
        for json_path, item in walk_records(mcp_data):
            name = first_text(item, "name", "title", "id")
            if name and any(k in item for k in ("url", "command", "transport", "description", "repository", "repo")):
                counts["mcp_servers"] += 1
                records.append({
                    "id": first_text(item, "id", "name") or json_path,
                    "type": "mcp_server",
                    "name": name,
                    "description": first_text(item, "description", "summary"),
                    "repository": first_text(item, "repository", "repo", "github"),
                    "endpoint": first_text(item, "url", "endpoint"),
                    "transport": first_text(item, "transport", "protocol"),
                    "source_file": "mcp-servers.json",
                    "source_json_path": json_path,
                    "content_status": "metadata_from_upstream_catalog",
                })

    counts["markdown_files"] = sum(1 for p in UPSTREAM.rglob("*.md") if ".git" not in p.parts)
    index = {
        "source": "https://github.com/davepoon/buildwithclaude",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": "upstream_curated_repository_only",
        "target_counts": TARGETS,
        "observed_counts": counts,
        "records": records,
        "note": "These counts describe the upstream Git checkout only, not the full Build with Claude website index.",
    }
    (CATALOG / "buildwithclaude-curated-index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    report = {
        "source_repository": REPO,
        "generated_at": index["generated_at"],
        "scope": index["scope"],
        "targets": TARGETS,
        "observed": counts,
        "target_reached": {
            key: counts.get(key, 0) >= target for key, target in TARGETS.items()
        },
        "files_preserved_at": str(UPSTREAM.relative_to(ROOT)),
        "index_file": "catalog/buildwithclaude-curated-index.json",
        "warning": "Phase 1 imports only the upstream curated Git repository. It does not include the full live website catalog.",
    }
    (CATALOG / "buildwithclaude-import-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
