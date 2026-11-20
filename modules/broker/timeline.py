import datetime

import vocab

ADULT_AGE = 18
YEAR = 365.25

RESIDENCE_MEAN_YEARS = 4.2
MIN_RESIDENCE_DAYS = 150.0
EMPLOYER_MEAN_YEARS = 4.0
MIN_EMPLOYER_DAYS = 180.0

RELOC_BETA = (2.0, 3.0)

UNIT_PROB = 0.34
DIRECTIONAL_PROB = 0.22

NAME_CHANGE_PROB = {"female": 0.78, "male": 0.05, "non-binary": 0.20}

CAREER_START_BY_LEVEL = {0: 17, 1: 18, 2: 19, 3: 20, 4: 22, 5: 24, 6: 27}

_CITY_BY_KEY = {c["city_country"]: c for c in vocab.CITIES}


def education_level(edu):
    for key, lvl in vocab.EDUCATION_KEYWORD_LEVEL:
        if key.lower() in edu.lower():
            return lvl
    return 1


def city_record(city_country):
    rec = _CITY_BY_KEY.get(city_country)
    if rec:
        return rec
    parts = [p.strip() for p in str(city_country).split(",")]
    city = parts[0] if parts else "Unknown"
    state = parts[1] if len(parts) > 1 and len(parts[1]) == 2 else "NY"
    return {"city": city, "state": state, "city_country": city_country,
            "lat": 0.0, "lon": 0.0, "tz": "America/New_York"}


def birth_date(persona, today, rng):
    age = int(persona["identity"]["age"])
    days = int(age * YEAR) + rng.randrange(0, 365)
    return today - datetime.timedelta(days=days)


def _zip_for(city_rec, rng):
    prefixes = vocab.STATE_ZIP3.get(city_rec["state"])
    if not prefixes:
        return "%05d" % rng.randrange(10000, 99999)
    i = sum(ord(c) for c in city_rec["city"]) % len(prefixes)
    return prefixes[i] + "%02d" % rng.randrange(0, 100)


def _phone_for(state, rng):
    codes = vocab.STATE_AREA_CODES.get(state, [212])
    return "(%d) %03d-%04d" % (rng.choice(codes),
                               rng.randrange(200, 1000),
                               rng.randrange(0, 10000))


def address_in(city_rec, rng):
    number = rng.choice([rng.randrange(1, 200), rng.randrange(100, 2000),
                         rng.randrange(1000, 10000)])
    name = rng.choice(vocab.STREET_NAMES)
    stype = rng.choice(vocab.STREET_TYPES)
    parts = [str(number)]
    if rng.random() < DIRECTIONAL_PROB:
        parts.append(rng.choice(vocab.DIRECTIONALS))
    parts.extend([name, stype])
    unit = ""
    if rng.random() < UNIT_PROB:
        kind = rng.choice(vocab.UNIT_TYPES)
        label = rng.choice([str(rng.randrange(1, 40)),
                            "%d%s" % (rng.randrange(1, 25), rng.choice("ABCD"))])
        unit = label if kind == "#" else "%s %s" % (kind, label)
        if kind == "#":
            unit = "#" + label
    return {"street_address": " ".join(parts), "unit": unit,
            "city": city_rec["city"], "state": city_rec["state"],
            "zip": _zip_for(city_rec, rng)}


def _spells(span_days, mean_days, min_days, rng):
    out = []
    end = 0.0
    while end > -span_days:
        dur = max(min_days, rng.expovariate(1.0 / mean_days))
        start = end - dur
        out.append({"start": start, "end": end})
        end = start
    if not out:
        out.append({"start": -span_days, "end": 0.0})
    out[-1]["start"] = min(out[-1]["start"], -span_days)
    return out


def _adult_span(persona):
    age = int(persona["identity"]["age"])
    return max(1.0, age - ADULT_AGE) * YEAR


def relocation_day(persona, rng):
    home = persona["geo"]["home_city"]
    born = persona["attributes"].get("birth_city_country", home)
    if born == home:
        return None
    span = _adult_span(persona)
    frac = rng.betavariate(*RELOC_BETA)
    return -span * (1.0 - frac)


def residences(persona, today, rng):
    span = _adult_span(persona)
    reloc = relocation_day(persona, rng)
    home = city_record(persona["geo"]["home_city"])
    born = city_record(persona["attributes"].get("birth_city_country",
                                                 persona["geo"]["home_city"]))
    out = []
    for sp in _spells(span, RESIDENCE_MEAN_YEARS * YEAR, MIN_RESIDENCE_DAYS, rng):
        mid = (sp["start"] + sp["end"]) / 2.0
        rec = home if (reloc is None or mid >= reloc) else born
        entry = dict(sp)
        entry.update(address_in(rec, rng))
        entry["phone"] = _phone_for(rec["state"], rng)
        out.append(entry)
    return out


def surnames(persona, today, rng):
    last = persona["identity"]["last_name"]
    sex = persona["identity"].get("sex", "female")
    status = persona["attributes"].get("relationship_status", "single")
    span = _adult_span(persona)
    base = [{"start": -span, "end": 0.0, "name_last": last}]
    if status not in ("married", "divorced", "widowed"):
        return base
    if rng.random() >= NAME_CHANGE_PROB.get(sex, 0.2):
        return base
    pool = [n for n in vocab.LAST_NAMES if n != last]
    maiden = rng.choice(pool)
    change = -span * rng.betavariate(2.0, 2.5)
    return [{"start": -span, "end": change, "name_last": maiden},
            {"start": change, "end": 0.0, "name_last": last}]


def emails(persona, today, rng, handles):
    first = persona["identity"]["first_name"].lower()
    last = persona["identity"]["last_name"].lower()
    forms = [
        "%s.%s" % (first, last),
        "%s%s" % (first, last),
        "%s%s" % (first[0], last),
        "%s_%s%d" % (first, last, rng.randrange(1, 100)),
        "%s%d" % (first, rng.randrange(60, 100)),
    ]
    if handles:
        forms.extend([str(h) for h in handles])
    local = rng.choice(forms)
    return "%s@%s" % (local, rng.choice(vocab.EMAIL_DOMAINS))


def offline_employers(persona, rng, n):
    occ = persona["attributes"].get("occupation", "")
    fam = vocab.OCCUPATION_TO_FAMILY.get(occ, "business")
    kinds = vocab.OCCUPATION_EMPLOYER_KIND.get(fam, ["Services"])
    out = []
    for _ in range(max(1, n)):
        out.append("%s %s %s" % (rng.choice(vocab.EMPLOYER_PREFIXES),
                                 rng.choice(kinds),
                                 rng.choice(vocab.EMPLOYER_SUFFIXES)))
    return out


def as_of(spells, day):
    if not spells:
        return {}
    for sp in spells:
        if sp["start"] <= day < sp["end"] or (sp["end"] == 0.0 and day >= sp["start"]):
            return sp
    oldest = min(spells, key=lambda s: s["start"])
    return oldest


