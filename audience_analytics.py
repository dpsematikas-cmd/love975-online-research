"""Aggregate-only analytics for the isolated test panel."""
from collections import Counter
from datetime import datetime, timedelta

AGE_ORDER = ["12-17", "15-24", "18-24", "25-34", "35-44", "45-54", "55-64", "65-74", "75+"]

FIELDS = [
    ("age", "Ηλικιακή κατανομή", False),
    ("gender", "Κατανομή φύλου", False),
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
            raw = (row[field] or "").strip() if field in row.keys() else ""
            values = {v.strip() for v in (raw.split("|") if multi else [raw]) if v.strip()}
            if values:
                base += 1
                counts.update(values)
        if field == "age":
            ordered = [(k, counts[k]) for k in AGE_ORDER if k != "15-24" or k in counts]
            ordered += [(k, n) for k, n in counts.items() if k not in AGE_ORDER]
        else:
            ordered = sorted(counts.items(), key=lambda x: (-x[1], x[0]))
        cards.append(dict(field=field, title=title, base=base, multi=multi, items=[
            dict(label=k, count=n, pct=round(100*n/base, 1) if base else 0)
            for k,n in ordered
        ]))
    today = datetime.now().date()
    days = [(today-timedelta(days=i)).isoformat() for i in range(13,-1,-1)]
    daily = Counter((row["created_at"] or "")[:10] for row in rows)
    # Exact joint profiles; multi-select combinations remain intact.
    groups = {}
    for row in rows:
        gender = row["gender"] if "gender" in row.keys() else None
        place = " | ".join(sorted({v.strip() for v in (row["listening_places"] or "").split("|") if v.strip()}))
        if not row["age"] or not place:
            continue
        key = (row["age"], gender or "Δεν καταγράφηκε", place)
        groups.setdefault(key, []).append(row)
    profiles = []
    for (age, gender, place), members in sorted(groups.items(), key=lambda pair: (-len(pair[1]), pair[0]))[:3]:
        if len(members) < 5:
            continue
        details = {}
        for field in ("listening_times", "listening_method", "favorite_station", "area"):
            counts = Counter()
            for member in members:
                counts.update({v.strip() for v in (member[field] or "").split("|") if v.strip()})
            details[field] = [{"label": label, "count": n} for label,n in counts.most_common(3)]
        profiles.append(dict(age=age, gender=gender, place=place, count=len(members),
                             pct=round(100*len(members)/len(rows),1), details=details))
    return dict(total=len(rows), cards=cards, profiles=profiles, daily=[
        dict(day=d, count=daily[d]) for d in days
    ])
