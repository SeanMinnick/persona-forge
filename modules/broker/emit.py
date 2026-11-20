import concurrent.futures
import datetime
import random

import llm

from .. import contract
from . import corrupt
from . import infer
from . import platform
from . import timeline
import opsec as opsec_mod
import vocab

MAX_OUT = 600

DUP_DIST = "poisson"
DUP_LAMBDA = 4.0
MAX_DUP = 5
ZIPF_S = 1.6

STALE_MEAN_DAYS = 1200.0
REFRESH_REF = 540.0
STALE_MIN_DAYS = 3.0

DOB_FULL = 0.60
DOB_MONTH = 0.15

NAME_SPLIT_PROB = 0.55

CONF_NOISE = 0.07

ALWAYS_PRESENT = ("name_first", "name_last", "state")

REC_PREFIX = "brk-%05d"


def _derive_rng(seed, persona_id, index):
    return random.Random("%s:%s:%d" % (seed, persona_id, index))


def _aliases(footprint, persona_id):
    out = []
    for assigned in footprint.values():
        out.extend(assigned.get(persona_id, []))
    return out


def _poisson(lam, rng):
    if lam <= 0:
        return 0
    import math
    p = math.exp(-lam)
    cdf = p
    k = 0
    u = rng.random()
    while u > cdf and k < MAX_DUP:
        k += 1
        p *= lam / k
        cdf += p
    return k


def _zipf(rng):
    w = [1.0 / (k ** ZIPF_S) for k in range(1, MAX_DUP + 1)]
    total = sum(w)
    r = rng.random() * total
    acc = 0.0
    for k, x in enumerate(w, start=1):
        acc += x
        if r < acc:
            return k
    return MAX_DUP


def dup_count(rng, frag):
    if rng.random() >= frag:
        return 0
    if DUP_DIST == "uniform":
        return rng.randint(1, MAX_DUP)
    if DUP_DIST == "zipf":
        return _zipf(rng)
    return max(1, _poisson(DUP_LAMBDA * frag, rng))


def record_age_days(rng, source, stale):
    mult = source["refresh_days"] / REFRESH_REF
    mean = max(STALE_MIN_DAYS, STALE_MEAN_DAYS * stale * mult)
    return rng.expovariate(1.0 / mean)


def _employer_system(persona, n):
    occ = persona["attributes"].get("occupation", "worker")
    city = persona["geo"]["home_city"]
    born = persona["attributes"].get("birth_city_country", city)
    return (
        "You name plausible employers for a fictional person's work history.\n"
        "Return ONLY JSON: {\"employers\": [\"<most recent>\", ...]} with exactly "
        "%d entries, ordered most recent first.\n\n"
        "Occupation: %s\nCurrent metro: %s\nEarlier metro: %s\n\n"
        "Each entry is a single employer name only, 2-5 words, the kind of "
        "business that actually hires this occupation in these metros. Mix small "
        "local firms with one or two larger regional ones. No addresses, no "
        "job titles, no commentary, no real company names."
        % (n, occ, city, born)
    )


def _employer_names(persona, n, use_llm, strict, rng, model=None):
    if use_llm:
        try:
            data = llm.complete_json(_employer_system(persona, n),
                                     "Name the employers now.", MAX_OUT,
                                     role=platform.MODEL_ROLE, model=model)
            names = [str(x).strip() for x in data.get("employers", []) if str(x).strip()]
            if names:
                while len(names) < n:
                    names.append(names[len(names) % len(names)])
                return names[:n], "llm"
            raise ValueError("no employers returned")
        except Exception as e:
            if strict:
                raise RuntimeError(
                    "broker employer generation failed for occupation '%s': %s"
                    % (persona["attributes"].get("occupation"), e)) from e
            print("  [broker] employer LLM failed (%s); offline" % e)
    return timeline.offline_employers(persona, rng, n), "offline"


def _plan_persona(persona, persona_id, index, seed, today, footprint):
    o = persona["opsec"]
    rng = _derive_rng(seed, persona_id, index)
    if rng.random() >= opsec_mod.broker_coverage(o):
        return None
    n_rec = 1 + dup_count(rng, opsec_mod.identity_fragmentation(o))
    born = timeline.birth_date(persona, today, rng)
    res = timeline.residences(persona, today, rng)
    sur = timeline.surnames(persona, today, rng)
    span = timeline._adult_span(persona)
    edu = persona["attributes"].get("education", "High School Diploma")
    start_age = timeline.CAREER_START_BY_LEVEL.get(timeline.education_level(edu), 18)
    career = max(1.0, int(persona["identity"]["age"]) - start_age) * timeline.YEAR
    emp_spells = timeline._spells(career, timeline.EMPLOYER_MEAN_YEARS * timeline.YEAR,
                                  timeline.MIN_EMPLOYER_DAYS, rng)
    aliases = _aliases(footprint, persona_id)
    household = infer.household_truth(persona, rng)
    party = infer.party_truth(persona, rng)
    stale = opsec_mod.record_staleness(o)
    overlap = opsec_mod.join_key_overlap(o)
    complete = opsec_mod.field_completeness(o)
    accuracy = opsec_mod.field_accuracy(o)
    slots = []
    for k in range(n_rec):
        source = dict(rng.choice(vocab.BROKER_SOURCES))
        age_days = min(span, record_age_days(rng, source, stale))
        slots.append({
            "k": k,
            "source": source,
            "age_days": age_days,
            "email": timeline.emails(persona, today, rng,
                                     aliases if rng.random() < overlap else []),
            "alias": (rng.choice(aliases)
                      if aliases and rng.random() < overlap else ""),
            "dob_roll": rng.random(),
            "pre_change": (k > 0 and len(sur) > 1
                           and rng.random() < NAME_SPLIT_PROB),
            "rng": random.Random(rng.random()),
        })
    return {"persona_id": persona_id, "persona": persona, "index": index,
            "opsec": o, "rng": rng, "born": born, "residences": res,
            "surnames": sur, "emp_spells": emp_spells, "span": span,
            "slots": slots, "stale": stale, "complete": complete,
            "accuracy": accuracy, "overlap": overlap, "n_rec": n_rec,
            "household": household, "party": party}


def _dob_string(born, roll):
    if roll < DOB_FULL:
        return born.strftime("%Y-%m-%d")
    if roll < DOB_FULL + DOB_MONTH:
        return born.strftime("%Y-%m")
    return born.strftime("%Y")


def _build(job, slot, today):
    persona = job["persona"]
    rng = slot["rng"]
    acc = job["accuracy"]
    day = -slot["age_days"]
    res = timeline.as_of(job["residences"], day)
    sur = timeline.as_of(job["surnames"], day)
    if slot.get("pre_change") and len(job["surnames"]) > 1:
        sur = job["surnames"][0]
    emp = timeline.as_of(job["employer_spells"], day)
    age_at = int(persona["identity"]["age"]) - int(slot["age_days"] // timeline.YEAR)
    truth = {
        "name_first": persona["identity"]["first_name"],
        "name_last": sur.get("name_last", persona["identity"]["last_name"]),
        "dob": _dob_string(job["born"], slot["dob_roll"]),
        "street_address": res.get("street_address", ""),
        "unit": res.get("unit", ""),
        "city": res.get("city", ""),
        "state": res.get("state", ""),
        "zip": res.get("zip", ""),
        "phone": res.get("phone", ""),
        "email": slot["email"],
        "employer": emp.get("employer", ""),
        "party": job["party"],
    }
    occ_pub, occ_true = infer.occupation_title(persona, acc, rng)
    truth["occupation_title"] = occ_pub
    clean = dict(truth)
    clean["occupation_title"] = occ_true

    res_now = timeline.as_of(job["residences"], 0.0)
    sur_now = timeline.as_of(job["surnames"], 0.0)
    emp_now = timeline.as_of(job["employer_spells"], 0.0)
    age_now = int(persona["identity"]["age"])
    current = dict(clean)
    current["name_last"] = sur_now.get("name_last",
                                       persona["identity"]["last_name"])
    for f in ("street_address", "unit", "city", "state", "zip", "phone"):
        current[f] = res_now.get(f, "")
    current["employer"] = emp_now.get("employer", "")
    current["occupation_title"] = occ_true

    inferred = {}
    infer_truth = {}
    for name in platform.INFERRED_FIELDS:
        if name in infer.LADDER:
            pub, tru = infer.ordinal(name, persona, age_at, job["household"],
                                     acc, rng)
        else:
            pub, tru = infer.marital_status(persona, acc, rng)
        if rng.random() < platform.INFER_BASE_PRESENCE[name] * job["complete"]:
            inferred[name] = pub
            infer_truth[name] = tru
            clean[name] = tru
            current[name] = infer.truth(name, persona, age_now,
                                        job["household"])

    allowed = set(slot["source"]["fields"])
    record = {}
    for f in platform.SOURCE_FIELDS:
        if f not in allowed:
            continue
        if not str(truth.get(f, "")):
            continue
        if f in ALWAYS_PRESENT or rng.random() < job["complete"]:
            record[f] = truth[f]
    for f in platform.APPENDED_FIELDS:
        if not str(truth.get(f, "")):
            continue
        if rng.random() < platform.APPEND_BASE_PRESENCE[f] * job["complete"]:
            record[f] = truth[f]

    eligible = [f for f in record if record[f]]
    log = {}
    if eligible:
        ws = [platform.FIELD_WEIGHT.get(f, 1.0) for f in eligible]
        mean_w = sum(ws) / len(ws)
        for f in eligible:
            w = platform.FIELD_WEIGHT.get(f, 1.0) / mean_w
            p = min(platform.FIELD_P_MAX, w * (1.0 - acc))
            if rng.random() >= p:
                continue
            mixture = platform.FIELD_CORRUPTORS.get(f)
            if not mixture:
                continue
            table = getattr(vocab, platform.FIELD_TABLE.get(f, ""), None) \
                if f in platform.FIELD_TABLE else None
            charset = corrupt.DIGITS if f in platform.NUMERIC_FIELDS else None
            applied = []
            value = record[f]
            n_mod = 1
            while n_mod < platform.MAX_MOD_PER_FIELD and rng.random() < (1.0 - acc):
                n_mod += 1
            for _ in range(n_mod):
                name = corrupt.pick(mixture, rng)
                if f in platform.LOCAL_PART_ONLY and "@" in value:
                    local, _, dom = value.partition("@")
                    hit = corrupt.apply(name, local, rng, table, charset)
                    new = (hit + "@" + dom) if hit else ""
                else:
                    new = corrupt.apply(name, value, rng, table, charset)
                if new != value:
                    applied.append(name)
                    value = new
                if name == "miss":
                    break
            if applied:
                log[f] = {"from": record[f], "to": value, "ops": applied}
                record[f] = value

    swapped = None
    for a, b, pr in platform.SWAP_PAIRS:
        if a in record and b in record and record[a] and record[b] \
                and rng.random() < pr:
            corrupt.swap_fields(record, a, b)
            swapped = [a, b]
            break

    record.update(inferred)
    if slot["alias"]:
        record["alias"] = slot["alias"]

    corrupted = len(log) + (1 if swapped else 0)
    denom = max(1, len(eligible))
    conf = platform.CONFIDENCE_FLOOR + platform.CONFIDENCE_SPAN * (
        1.0 - float(corrupted) / denom) + rng.gauss(0, CONF_NOISE)
    record["confidence"] = round(max(platform.CONFIDENCE_MIN,
                                     min(platform.CONFIDENCE_MAX, conf)), 3)
    record["source"] = slot["source"]["source"]
    record["record_date"] = (today - datetime.timedelta(
        days=int(slot["age_days"]))).strftime("%Y-%m-%d")

    for f in [f for f in record if str(record[f]) == ""]:
        del record[f]

    stale_addr = bool(res.get("end", 0.0) != 0.0)
    signal = {
        "record_age_days": int(slot["age_days"]),
        "stale_address": stale_addr,
        "stale_surname": bool(sur.get("end", 0.0) != 0.0),
        "stale_employer": bool(emp.get("end", 0.0) != 0.0),
        "corrupted_fields": log,
        "swapped_fields": swapped,
        "inference_truth": infer_truth,
        "inference_wrong": sorted(k for k, v in infer_truth.items()
                                  if inferred.get(k) != v),
        "occupation_truth": occ_true,
        "occupation_wrong": bool("occupation_title" in record
                                 and occ_pub != occ_true),
        "true_city": persona["geo"]["home_city"],
        "clean": {f: clean[f] for f in record if f in clean},
        "current": {f: current[f] for f in record if f in current},
        "accuracy": round(acc, 4),
        "fields_present": sorted(record),
        "eligible_fields": sorted(eligible),
    }
    return record, signal


def emit(personas, footprint, out_dir, seed, today, strict=False, model=None, workers=1):
    use_llm = llm.available()
    if strict and not use_llm:
        raise RuntimeError("broker --strict requires an available LLM backend")

    key = contract.new_module_key(platform.ID)
    jobs = []
    for index, persona_id in enumerate(sorted(personas)):
        job = _plan_persona(personas[persona_id], persona_id, index, seed,
                            today, footprint)
        if job:
            jobs.append(job)

    def run(job):
        names, src = _employer_names(job["persona"], len(job["emp_spells"]),
                                     use_llm, strict, job["rng"], model=model)
        pool = [n for n in names if str(n).strip()] or ["Self Employed"]
        job["employer_spells"] = [
            dict(sp, employer=str(pool[i % len(pool)]).strip())
            for i, sp in enumerate(job["emp_spells"])]
        job["gen_source"] = src
        return job

    n_workers = max(1, int(workers))
    if n_workers > 1 and use_llm and len(jobs) > 1:
        print("  [broker] %d personas over %d workers" % (len(jobs), n_workers))
        with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as ex:
            list(ex.map(run, jobs))
    else:
        for job in jobs:
            run(job)

    built = []
    cluster = 0
    for job in jobs:
        cluster += 1
        for slot in job["slots"]:
            fields, signal = _build(job, slot, today)
            built.append((job, slot, cluster, fields, signal))

    random.Random("%s:%s:order" % (seed, platform.ID)).shuffle(built)

    records = []
    for n, (job, slot, cluster, fields, signal) in enumerate(built, start=1):
        rec_id = REC_PREFIX % n
        records.append(contract.make_record(
            rec_id, platform.ID, rec_id, channel=platform.CHANNEL,
            record_type="broker_record", **fields))
        key["account_to_persona"][rec_id] = job["persona_id"]
        key["obs_to_persona"][rec_id] = job["persona_id"]
        key["obs_signal"][rec_id] = signal
        key["account_meta"][rec_id] = {
            "opsec": job["opsec"],
            "coverage": round(opsec_mod.broker_coverage(job["opsec"]), 4),
            "fragmentation": round(
                opsec_mod.identity_fragmentation(job["opsec"]), 4),
            "staleness": round(job["stale"], 4),
            "completeness": round(job["complete"], 4),
            "accuracy": round(job["accuracy"], 4),
            "join_key_overlap": round(job["overlap"], 4),
            "records_for_persona": job["n_rec"],
            "is_original": slot["k"] == 0,
            "cluster": cluster,
            "dup_index": None if slot["k"] == 0 else slot["k"] - 1,
            "febrl_id": ("rec-%d-org" % cluster if slot["k"] == 0
                         else "rec-%d-dup-%d" % (cluster, slot["k"] - 1)),
            "source": slot["source"]["source"],
            "generation": {"source": job["gen_source"], "short": {}},
        }

    path = contract.write_observation_file(out_dir, "broker_records.jsonl", records)
    contract.write_module_key(out_dir, platform.ID, key)
    print("  [broker] %d records for %d of %d personas"
          % (len(records), len(jobs), len(personas)))
    return {"observations": len(records), "records": len(records),
            "personas_covered": len(jobs), "record_path": path}
