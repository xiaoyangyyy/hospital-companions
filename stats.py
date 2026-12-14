import csv
import collections

rows = list(csv.DictReader(open("data/companion_quotes.csv", encoding="utf-8-sig")))
c = collections.Counter(r["country"] for r in rows)
print("quotes", len(rows))
print("hospitals", len({r["hospital_id"] for r in rows}))
print("countries", len([k for k in c if k]))
print("top", c.most_common(22))
for k in [
    "Italy",
    "Spain",
    "France",
    "People's Republic of China",
    "Czech Republic",
    "Hungary",
    "Poland",
    "Germany",
    "Japan",
    "United States",
]:
    print(k, c.get(k, 0), "hosp", len({r["hospital_id"] for r in rows if r["country"] == k}))
print("overnight yes", sum(1 for r in rows if r["overnight"] == "yes"))
