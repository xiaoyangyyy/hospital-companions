"""Collect official hospital websites from Wikidata.

Hospital is Q16917. Official website is P856. Country is P17.
The query service currently allows about one request per minute, so
pages are fetched slowly and a 429 waits before retrying.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "data" / "directory.jsonl"
LOG = ROOT / "data" / "directory_log.txt"
UA = "hospital-companions/0.1 (research; public Wikidata SPARQL)"
ENDPOINT = "https://query.wikidata.org/sparql"
PAGE = 1500


def log(line: str) -> None:
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    print(line, flush=True)


def sparql(query: str) -> dict:
    url = ENDPOINT + "?" + urllib.parse.urlencode({"query": query, "format": "json"})
    req = urllib.request.Request(
        url,
        headers={"User-Agent": UA, "Accept": "application/sparql-results+json"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_page(offset: int) -> list[dict]:
    q = f"""
    SELECT ?item ?itemLabel ?site ?countryLabel WHERE {{
      ?item wdt:P31 wd:Q16917 .
      ?item wdt:P856 ?site .
      OPTIONAL {{ ?item wdt:P17 ?country . }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}
    LIMIT {PAGE}
    OFFSET {offset}
    """
    last_err = None
    for attempt in range(8):
        try:
            data = sparql(q)
            rows = []
            for b in data["results"]["bindings"]:
                rows.append({
                    "id": b["item"]["value"].rsplit("/", 1)[-1],
                    "name": b.get("itemLabel", {}).get("value", ""),
                    "website": b["site"]["value"],
                    "country": b.get("countryLabel", {}).get("value", ""),
                })
            return rows
        except urllib.error.HTTPError as exc:
            last_err = exc
            wait = 70 if exc.code == 429 else 20
            log(f"offset {offset} HTTP {exc.code}, wait {wait}s, attempt {attempt + 1}")
            time.sleep(wait)
        except Exception as exc:
            last_err = exc
            log(f"offset {offset} {type(exc).__name__}: {exc}, attempt {attempt + 1}")
            time.sleep(30)
    raise RuntimeError(f"offset {offset} failed: {last_err}")


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    if OUT.exists():
        for line in OUT.read_text(encoding="utf-8").splitlines():
            if line.strip():
                seen.add(json.loads(line)["id"] + "|" + json.loads(line)["website"])
    offset = 0
    # Resume from existing count if a previous run wrote rows.
    if seen:
        offset = (len(seen) // PAGE) * PAGE
    while True:
        rows = fetch_page(offset)
        added = 0
        with OUT.open("a", encoding="utf-8") as fh:
            for row in rows:
                key = row["id"] + "|" + row["website"]
                if key in seen:
                    continue
                seen.add(key)
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                added += 1
        log(f"offset {offset} got {len(rows)} added {added} total {len(seen)}")
        if len(rows) < PAGE:
            break
        offset += PAGE
        time.sleep(65)
    log(f"directory rows: {len(seen)}")


if __name__ == "__main__":
    main()
