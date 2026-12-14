"""Add children's hospitals and university hospitals that are not already listed."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "data" / "directory.jsonl"
LOG = ROOT / "data" / "directory_more_log.txt"
UA = "hospital-companions/0.1 (research; public Wikidata SPARQL)"
ENDPOINT = "https://query.wikidata.org/sparql"
CLASSES = [
    ("Q1068172", "children's hospital"),
    ("Q1059324", "university hospital"),
]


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


def fetch_class(qid: str) -> list[dict]:
    q = f"""
    SELECT ?item ?itemLabel ?site ?countryLabel WHERE {{
      ?item wdt:P31/wdt:P279* wd:{qid} .
      ?item wdt:P856 ?site .
      OPTIONAL {{ ?item wdt:P17 ?country . }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}
    LIMIT 1500
    """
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
            wait = 70 if exc.code == 429 else 20
            log(f"{qid} HTTP {exc.code}, wait {wait}s, attempt {attempt + 1}")
            time.sleep(wait)
        except Exception as exc:
            log(f"{qid} {type(exc).__name__}: {exc}, attempt {attempt + 1}")
            time.sleep(30)
    return []


def main() -> None:
    seen: set[str] = set()
    if OUT.exists():
        for line in OUT.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                seen.add(row["id"] + "|" + row["website"])
    added_total = 0
    with OUT.open("a", encoding="utf-8") as fh:
        for qid, label in CLASSES:
            rows = fetch_class(qid)
            added = 0
            for row in rows:
                key = row["id"] + "|" + row["website"]
                if key in seen:
                    continue
                seen.add(key)
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                added += 1
            added_total += added
            log(f"{label} {qid} got {len(rows)} added {added}")
            time.sleep(65)
    log(f"added {added_total}")


if __name__ == "__main__":
    main()
