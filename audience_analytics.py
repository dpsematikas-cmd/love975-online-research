"""Aggregate-only analytics for the isolated test panel."""
from collections import Counter
from datetime import datetime, timedelta

FIELDS = [
    ("age", "Ηλικιακή κατανομή", False),
    ("favorite_station", "Αγαπημένος σταθμός", False),
    ("weekly_stations", "Άλλοι σταθμοί", True),
    ("listening_places", "Χώρος ακρόασης", True),
    ("listening_method", "Τρόπος ακρόασης", False),
    ("listening_times", "Ώρες ακρόασης", True),
    ("area", "Περιοχή κατοικίας", False),
]

def build_audience(rows):
    rows = list(rows)
    cards = []
    for field, title, multi in FIELDS:
        counts = Counter()
        base = 0
        for row in rows:
            raw = (row[field] or "").strip()
            values = {v.strip() for v in (raw.split("|") if multi else [raw]) if v.strip()}
            if values:
                base += 1
                counts.update(values)
        cards.append(dict(title=title, base=base, multi=multi, items=[
            dict(label=k, count=n, pct=round(100*n/base, 1))
            for k,n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))
        ]))
    today = datetime.now().date()
    days = [(today-timedelta(days=i)).isoformat() for i in range(13,-1,-1)]
    daily = Counter((row["created_at"] or "")[:10] for row in rows)
    return dict(total=len(rows), cards=cards, daily=[
        dict(day=d, count=daily[d]) for d in days
    ])
