"""Bake rates into index.html.

Called by amerigy_rate_scraper.py after rates.json is written. Replaces two
marked blocks in index.html:

  <!--RATES-DATA-->...<!--/RATES-DATA-->    compact JSON the page script reads
  <!--RATES-TABLE-->...<!--/RATES-TABLE-->  plain HTML table of today's lowest
                                            rates by utility (works with no JS,
                                            and gives search engines real prices)
"""

import html
import json
import re
from datetime import datetime, timezone

AREAS = [
    ("oncor", "Oncor", "Dallas–Fort Worth, East and Central Texas"),
    ("centerpoint", "CenterPoint", "Houston area"),
    ("aep", "AEP Texas", "Corpus Christi, the Valley, Abilene, West Texas"),
    ("tnmp", "TNMP", "parts of Central, South and West Texas"),
    ("lubbock", "Lubbock Power & Light", "Lubbock"),
]


def compact(output):
    """Shrink rates.json for inline use: suppliers listed once, plans as short dicts."""
    suppliers = {}
    plans = []
    for p in output["plans"]:
        name = p["supplier"]
        suppliers.setdefault(name, {"logo": p.get("logo", ""), "enroll": p.get("enroll_url", "")})
        plans.append({
            "s": name,
            "n": p.get("plan_name", ""),
            "a": p.get("service_area", ""),
            "t": p.get("term", 0),
            "r": p.get("rate"),
            "p5": p.get("p500"),
            "p10": p.get("p1000"),
            "p20": p.get("p2000") or p.get("rate"),
            "g": p.get("renewable_pct", 0),
            "x": 1 if p.get("usage_sensitive") else 0,
            "etf": p.get("etf", ""),
            "efl": p.get("efl_url", ""),
            "tos": p.get("tos_url", ""),
            "yrac": p.get("yrac_url", ""),
            "fee": p.get("base_fee_note", ""),
        })
    return {"updated": output.get("updated_at"), "suppliers": suppliers, "plans": plans}


def lowest_by_area(output):
    rows = []
    for key, label, where in AREAS:
        pool = [p for p in output["plans"]
                if p.get("service_area") == key and not p.get("usage_sensitive")
                and (p.get("p1000") or p.get("rate"))]
        if not pool:
            continue
        best = min(pool, key=lambda p: p.get("p1000") or p.get("rate"))
        rows.append((label, where, best))
    return rows


def table_html(output):
    rows = lowest_by_area(output)
    try:
        when = datetime.strptime(output["updated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        when_txt = when.strftime("%B %-d, %Y")
    except Exception:
        when_txt = ""
    out = ['<table class="today-table"><caption>Lowest fixed-rate plan in each utility area'
           + (f", {html.escape(when_txt)}" if when_txt else "") + '</caption>',
           '<thead><tr><th scope="col">Utility area</th><th scope="col">Plan</th>'
           '<th scope="col">Term</th><th scope="col">At 1,000 kWh</th><th scope="col">At 2,000 kWh</th></tr></thead><tbody>']
    for label, where, p in rows:
        p10 = p.get("p1000")
        p20 = p.get("p2000") or p.get("rate")
        out.append(
            f'<tr><th scope="row">{html.escape(label)}<span>{html.escape(where)}</span></th>'
            f'<td>{html.escape(p["supplier"])} – {html.escape(p.get("plan_name") or "")}</td>'
            f'<td>{p["term"]} mo</td>'
            f'<td>{(f"{p10:.1f}¢" if p10 else "—")}</td>'
            f'<td>{(f"{p20:.1f}¢" if p20 else "—")}</td></tr>')
    out.append("</tbody></table>")
    return "".join(out)


def bake(path, output):
    page = open(path, encoding="utf-8").read()
    data = json.dumps(compact(output), separators=(",", ":")).replace("</", "<\\/")
    data_block = f'<!--RATES-DATA--><script id="rates-data" type="application/json">{data}</script><!--/RATES-DATA-->'
    table_block = f"<!--RATES-TABLE-->{table_html(output)}<!--/RATES-TABLE-->"
    new = re.sub(r"<!--RATES-DATA-->.*?<!--/RATES-DATA-->", lambda m: data_block, page, flags=re.S)
    new = re.sub(r"<!--RATES-TABLE-->.*?<!--/RATES-TABLE-->", lambda m: table_block, new, flags=re.S)
    if new == page and "<!--RATES-DATA-->" not in page:
        raise RuntimeError("markers not found in index.html")
    open(path, "w", encoding="utf-8").write(new)
    print(f"  Pre-rendered {len(output['plans'])} plans into {path}")


if __name__ == "__main__":
    bake("index.html", json.load(open("rates.json")))
