#!/usr/bin/env python3
"""Inspect public Build with Claude pages and linked JS for catalog API clues.

Discovery only: fetches public HTML/JS assets, records candidate route strings,
and DOES NOT call candidate API endpoints. No login, cookies, or credentials.
"""
import json
import re
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

BASE = "https://buildwithclaude.com"
PAGES = ("/", "/plugins", "/skills", "/mcp-servers")
OUT = Path("catalog/buildwithclaude-web-discovery.json")
MAX_SCRIPTS = 40
MAX_BYTES = 8 * 1024 * 1024
TIMEOUT = 20
UA = "NOVA-Catalog-Discovery/1.0 (public-page-inspection)"


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = []
        self.links = []
        self.in_title = False
        self.title_text = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and attrs.get("src"):
            self.scripts.append(attrs["src"])
        if tag == "link" and attrs.get("href"):
            self.links.append({"rel": attrs.get("rel", ""), "href": attrs["href"]})
        if tag == "title":
            self.in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title_text.append(data)


def get(url):
    req = Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urlopen(req, timeout=TIMEOUT) as response:
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            data = data[:MAX_BYTES]
        return data.decode("utf-8", errors="replace"), response.status, response.headers.get("Content-Type", "")


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    result = {
        "source": BASE,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mode": "public_html_and_linked_js_discovery_only",
        "api_requests_made": False,
        "pages": [],
        "script_assets": [],
        "candidate_routes": [],
        "notes": [
            "Candidate routes extracted from public client bundles are not confirmed APIs.",
            "Do not bulk-call a candidate route until documentation, terms, pagination, and rate limits are verified."
        ],
    }
    scripts = set()
    for path in PAGES:
        url = urljoin(BASE, path)
        try:
            html, status, ctype = get(url)
            parser = Assets()
            parser.feed(html)
            scripts.update(urljoin(url, src) for src in parser.scripts)
            result["pages"].append({
                "url": url, "http_status": status, "content_type": ctype,
                "title": "".join(parser.title_text).strip(),
                "script_count": len(parser.scripts),
                "link_hints": parser.links[:30],
            })
        except Exception as exc:
            result["pages"].append({"url": url, "error": f"{type(exc).__name__}: {exc}"})

    route_re = re.compile(
        r"""(?:"|')((?:https?://[^"'\\s]+)?/api/[A-Za-z0-9_./?=&:-]+|"""
        r"""/graphql(?:\?[A-Za-z0-9_=&.-]+)?|"""
        r"""/(?:api/)?(?:plugins|skills|mcp-servers)(?:/[A-Za-z0-9_./?=&:-]*)?)(?:"|')""",
        re.I,
    )
    for asset_url in sorted(scripts)[:MAX_SCRIPTS]:
        item = {"url": asset_url}
        try:
            body, status, ctype = get(asset_url)
            item.update({"http_status": status, "content_type": ctype, "bytes_scanned": len(body)})
            found = sorted(set(route_re.findall(body)))
            item["route_candidates"] = found[:250]
            for route in found:
                result["candidate_routes"].append({"route": route, "found_in": asset_url})
        except Exception as exc:
            item["error"] = f"{type(exc).__name__}: {exc}"
        result["script_assets"].append(item)

    unique = {}
    for entry in result["candidate_routes"]:
        unique[(entry["route"], entry["found_in"])] = entry
    result["candidate_routes"] = sorted(unique.values(), key=lambda x: (x["route"], x["found_in"]))
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved: {OUT}")
    print(f"Pages inspected: {len(result['pages'])}")
    print(f"JS assets inspected: {len(result['script_assets'])}")
    print(f"Candidate route strings: {len(result['candidate_routes'])}")
    print("No candidate API routes were called.")


if __name__ == "__main__":
    main()
