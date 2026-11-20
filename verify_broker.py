"""
verify_broker.py - broker fidelity report: how far the published records drift
from ground truth, and whether any record is internally impossible

    python verify_broker.py output/brk_live_full
    python verify_broker.py output/brk_live_full --sample 3
    python verify_broker.py output/brk_live_full --persona pers_014

"""

import argparse
import io
import json
import os
import re

import vocab
from modules import contract
from modules.broker import infer
from modules.broker import platform
from modules.broker import timeline

META_FIELDS = ("obs_id", "module", "channel", "record_type", "account_id",
               "confidence", "source", "record_date", "alias")

CLAIM_FIELDS = tuple(platform.SOURCE_FIELDS) + tuple(platform.APPENDED_FIELDS) \
    + tuple(platform.INFERRED_FIELDS)

NUMERIC_OK = re.compile(r"^[0-9()\-\. ]+$")
REC_ID = re.compile(r"^brk-\d{5}$")
STEM = re.compile(r"^[a-z]+-\d+$")

OPSEC_BANDS = [(0, 24), (25, 49), (50, 74), (75, 100)]

CAUSE_ORDER = ["swap", "typo+stale", "typo", "misinfer+stale",
               "misinfer", "stale"]


def load(out_dir):
    key = json.load(io.open(os.path.join(out_dir, "answer_key", "broker.json"),
                            encoding="utf-8"))
    recs = []
    path = os.path.join(out_dir, "observations", "broker_records.jsonl")
    for line in io.open(path, encoding="utf-8"):
        if line.strip():
            recs.append(json.loads(line))
    man = json.load(io.open(os.path.join(out_dir, "manifest.json"),
                            encoding="utf-8"))
    pop = None
    pop_path = os.path.join("populations", man.get("input", ""))
    if os.path.exists(pop_path):
        pop = json.load(io.open(pop_path, encoding="utf-8"))
    fp_path = os.path.join(out_dir, "answer_key", "footprint.json")
    fp = json.load(io.open(fp_path, encoding="utf-8")) \
        if os.path.exists(fp_path) else {}
    return key, recs, pop, fp, man


def same(field, published, other):
    p = str(published).strip()
    o = str(other).strip()
    if field == "dob":
        return o.startswith(p) or p.startswith(o)
    return p.lower() == o.lower()


def classify(rec, sig):
    clean = sig.get("clean", {})
    current = sig.get("current", {})
    swapped = set(sig.get("swapped_fields") or [])
    out = {}
    for f in CLAIM_FIELDS:
        if f not in rec or not str(rec[f]):
            continue
        p = rec[f]
        c = clean.get(f, p)
        u = current.get(f, c)
        typo = not same(f, p, c)
        stale = not same(f, c, u)
        div = not same(f, p, u)
        semantic = f in platform.INFERRED_FIELDS or (
            f == "occupation_title" and sig.get("occupation_wrong"))
        wrong = "misinfer" if semantic else "typo"
        if not div:
            cause = None
        elif f in swapped:
            cause = "swap"
        elif typo and stale:
            cause = wrong + "+stale"
        elif typo:
            cause = wrong
        else:
            cause = "stale"
        out[f] = {"published": p, "clean": c, "current": u,
                  "divergent": div, "cause": cause,
                  "typo": typo, "stale": stale}
    return out


def ladder_distance(field, a, b):
    ladder = infer.LADDER.get(field)
    if not ladder or a not in ladder or b not in ladder:
        return 0
    return abs(ladder.index(a) - ladder.index(b))


def inconsistencies(recs, key, pop, fp, man):
    problems = []
    a2p = key["account_to_persona"]
    sig_all = key["obs_signal"]
    meta_all = key["account_meta"]
    today = man.get("today", "9999-12-31")
    orgs = {}
    household = {}
    party = {}
    alias_owner = {}
    for assigned in fp.values():
        for pid, handles in assigned.items():
            for h in handles:
                alias_owner[h] = pid

    for rec in recs:
        rid = rec["obs_id"]
        sig = sig_all.get(rid, {})
        pid = a2p.get(rid)
        tag = "%s/%s" % (rid, pid)
        if not REC_ID.match(rid):
            problems.append("%s malformed record id" % tag)
        if pid is None:
            problems.append("%s not in account_to_persona" % tag)
            continue
        if meta_all.get(rid, {}).get("is_original"):
            orgs[pid] = orgs.get(pid, 0) + 1
        for f in rec:
            if f not in contract.ALLOWED_OBS_FIELDS:
                problems.append("%s field '%s' not in contract" % (tag, f))
        if rec.get("record_date", "") > today:
            problems.append("%s record_date %s is in the future"
                            % (tag, rec["record_date"]))
        conf = rec.get("confidence")
        if conf is None or not (platform.CONFIDENCE_MIN <= conf
                                <= platform.CONFIDENCE_MAX):
            problems.append("%s confidence %r out of range" % (tag, conf))
        for f in platform.NUMERIC_FIELDS:
            v = rec.get(f)
            if v and not NUMERIC_OK.match(str(v)):
                problems.append("%s %s=%r has non-numeric characters"
                                % (tag, f, v))
        clean = sig.get("clean", {})
        if clean.get("state") and clean.get("zip"):
            pool = vocab.STATE_ZIP3.get(clean["state"], [])
            if pool and clean["zip"][:3] not in pool:
                problems.append("%s clean zip %s invalid for state %s"
                                % (tag, clean["zip"], clean["state"]))
        for f, pub in clean.items():
            if f in infer.LADDER:
                d = ladder_distance(f, rec.get(f, ""), pub)
                cap = platform.MAX_SHIFT.get(f)
                if cap is not None and d > cap:
                    problems.append("%s %s displaced %d > MAX_SHIFT %d"
                                    % (tag, f, d, cap))
        if "household_size" in clean:
            prev = household.setdefault(pid, clean["household_size"])
            if prev != clean["household_size"]:
                problems.append("%s household truth %s but %s elsewhere"
                                % (tag, clean["household_size"], prev))
        if "party" in clean:
            prev = party.setdefault(pid, clean["party"])
            if prev != clean["party"]:
                problems.append("%s party truth %s but %s elsewhere"
                                % (tag, clean["party"], prev))
        if rec.get("alias"):
            owner = alias_owner.get(rec["alias"])
            if owner is None:
                problems.append("%s alias %r is not a real handle"
                                % (tag, rec["alias"]))
            elif owner != pid:
                problems.append("%s alias %r belongs to %s"
                                % (tag, rec["alias"], owner))
        if pop and pid in pop:
            age = int(pop[pid]["identity"]["age"])
            span = max(0.0, (age - timeline.ADULT_AGE) * timeline.YEAR)
            if sig.get("record_age_days", 0) > span + 1:
                problems.append("%s record_age %dd exceeds adult span %dd"
                                % (tag, sig["record_age_days"], span))
            if "age_range" in clean:
                age_at = age - int(sig.get("record_age_days", 0)
                                   // timeline.YEAR)
                want = infer.BANDS[infer.age_band_index(age_at)]
                if clean["age_range"] != want:
                    problems.append("%s age_range truth %s but age %d at "
                                    "record date wants %s"
                                    % (tag, clean["age_range"], age_at, want))
    for pid, n in orgs.items():
        if n != 1:
            problems.append("%s has %d original records" % (pid, n))
    seen = {}
    for rec in recs:
        rid = rec["obs_id"]
        if rid in seen:
            problems.append("%s duplicate obs_id" % rid)
        seen[rid] = True
        for f in ("obs_id", "account_id"):
            v = str(rec.get(f, ""))
            if not STEM.match(v):
                problems.append("%s %s=%r is not a flat per-record id"
                                % (rid, f, v))
    covered = set(a2p.values())
    for pid in sorted(covered - set(orgs)):
        problems.append("%s has no original record" % pid)
    return problems


def report(recs, key, pop, fp, man):
    sig_all = key["obs_signal"]
    meta_all = key["account_meta"]
    fields = 0
    divergent = 0
    causes = dict((c, 0) for c in CAUSE_ORDER)
    per_field = {}
    per_band = dict((b, [0, 0, 0]) for b in OPSEC_BANDS)
    fact = [0, 0]
    infd = [0, 0]
    for rec in recs:
        rid = rec["obs_id"]
        cls = classify(rec, sig_all.get(rid, {}))
        o = meta_all.get(rid, {}).get("opsec", 0)
        band = next(b for b in OPSEC_BANDS if b[0] <= o <= b[1])
        for f, d in cls.items():
            fields += 1
            st = per_field.setdefault(f, [0, 0, {}])
            st[0] += 1
            per_band[band][0] += 1
            layer = infd if f in platform.INFERRED_FIELDS else fact
            layer[0] += 1
            if d["divergent"]:
                layer[1] += 1
                divergent += 1
                causes[d["cause"]] += 1
                st[1] += 1
                st[2][d["cause"]] = st[2].get(d["cause"], 0) + 1
                per_band[band][1] += 1
        per_band[band][2] += 1

    personas = len(set(key["account_to_persona"].values()))
    possible = len(recs) * len(CLAIM_FIELDS)
    pct = (100.0 * divergent / fields) if fields else 0.0
    print("BROKER FIDELITY - %s" % man.get("input", "?"))
    print("  records %d   personas %d   claim fields %d (%.1f per record)"
          % (len(recs), personas, fields, float(fields) / max(1, len(recs))))
    print("  published %d of %d possible claim slots (%.1f%% complete)"
          % (fields, possible, 100.0 * fields / max(1, possible)))
    a2p = key["account_to_persona"]
    sizes = {}
    for pid in a2p.values():
        sizes[pid] = sizes.get(pid, 0) + 1
    adj = sum(1 for i in range(len(recs) - 1)
              if a2p[recs[i]["obs_id"]] == a2p[recs[i + 1]["obs_id"]])
    chance = sum(n * (n - 1) for n in sizes.values()) / float(max(1, len(recs)))
    print("  file order: %d same-persona adjacent pairs (chance %.1f)"
          % (adj, chance))
    print("")
    print("  DIVERGENT FROM TRUTH   %d / %d   %.1f%%"
          % (divergent, fields, pct))
    for c in CAUSE_ORDER:
        if causes[c]:
            print("    %-12s %5d   %5.1f%%"
                  % (c, causes[c], 100.0 * causes[c] / fields))
    print("")
    for label, group in (("factual", fact), ("inferred", infd)):
        n, d = group
        if n:
            print("  %-10s claims %5d   divergent %5d   %5.1f%%"
                  % (label, n, d, 100.0 * d / n))
    print("")
    print("  %-17s %6s %6s %7s  %s" % ("field", "pub", "div", "rate", "causes"))
    for f in CLAIM_FIELDS:
        if f not in per_field:
            continue
        n, d, cs = per_field[f]
        detail = " ".join("%s=%d" % (c, cs[c]) for c in CAUSE_ORDER if c in cs)
        print("  %-17s %6d %6d %6.1f%%  %s"
              % (f, n, d, 100.0 * d / n, detail))
    print("")
    print("  %-10s %7s %7s %8s" % ("opsec", "recs", "fields", "divergence"))
    for b in OPSEC_BANDS:
        n, d, r = per_band[b]
        if not n:
            continue
        print("  %-10s %7d %7d %7.1f%%" % ("%d-%d" % b, r, n, 100.0 * d / n))
    return pct


def verdict(d):
    if not d["divergent"]:
        return "ok"
    return d["cause"]


def sample(recs, key, pop, man, n, only=None):
    a2p = key["account_to_persona"]
    sig_all = key["obs_signal"]
    meta_all = key["account_meta"]
    by_persona = {}
    for rec in recs:
        by_persona.setdefault(a2p[rec["obs_id"]], []).append(rec)
    order = sorted(by_persona, key=lambda p: (-len(by_persona[p]), p))
    if only:
        order = [p for p in order if p in only]
    else:
        order = order[:n]
    for pid in order:
        group = by_persona[pid]
        p = pop[pid] if pop and pid in pop else None
        meta = meta_all[group[0]["obs_id"]]
        print("")
        print("=" * 78)
        if p:
            a = p["attributes"]
            print("%s   opsec %d   %s %s, %d, %s"
                  % (pid, p["opsec"], p["identity"]["first_name"],
                     p["identity"]["last_name"], a["age"], a["sex"]))
            print("  now      %s | %s | %s | income %s | %s"
                  % (a["city_country"], a["occupation"], a["education"],
                     a["income_level"], a["relationship_status"]))
            print("  born     %s" % a["birth_city_country"])
        else:
            print("%s   opsec %d" % (pid, meta["opsec"]))
        print("  channels coverage %.2f  accuracy %.2f  staleness %.2f  "
              "completeness %.2f  join %.2f"
              % (meta["coverage"], meta["accuracy"], meta["staleness"],
                 meta["completeness"], meta["join_key_overlap"]))
        for rec in sorted(group, key=lambda r: (
                not meta_all[r["obs_id"]].get("is_original"),
                r["obs_id"])):
            sig = sig_all[rec["obs_id"]]
            cls = classify(rec, sig)
            div = sum(1 for d in cls.values() if d["divergent"])
            print("")
            rm = meta_all[rec["obs_id"]]
            print("  %-12s %-9s %-22s %s  %dd old  conf %.3f  %d/%d wrong"
                  % (rec["obs_id"],
                     "original" if rm.get("is_original") else
                     "dup %d" % rm.get("dup_index", 0),
                     rec["source"], rec["record_date"],
                     sig["record_age_days"], rec["confidence"], div, len(cls)))
            if rec.get("alias"):
                print("    %-17s %-28s %s" % ("alias", rec["alias"],
                                              "join key"))
            for f in CLAIM_FIELDS:
                d = cls.get(f)
                if not d:
                    continue
                note = ""
                if d["divergent"]:
                    note = "true: %s" % (d["current"] or "(none)")
                    if d["typo"] and d["stale"]:
                        note = "wrote: %s   true: %s" \
                            % (d["clean"], d["current"] or "(none)")
                print("    %-17s %-28s %-10s %s"
                      % (f, str(d["published"])[:28], verdict(d), note))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--persona", action="append", default=[])
    ap.add_argument("--max-divergence", type=float, default=None)
    args = ap.parse_args()
    key, recs, pop, fp, man = load(args.out_dir)
    pct = report(recs, key, pop, fp, man)
    problems = inconsistencies(recs, key, pop, fp, man)
    print("")
    if problems:
        print("INCONSISTENT - %d impossible record(s):" % len(problems))
        for q in problems[:25]:
            print("  -", q)
    else:
        print("CONSISTENT - no impossible records.")
    if args.sample or args.persona:
        sample(recs, key, pop, man, args.sample or 3, args.persona or None)
    if problems:
        raise SystemExit(1)
    if args.max_divergence is not None and pct > args.max_divergence:
        print("DIVERGENCE %.1f%% exceeds --max-divergence %.1f%%"
              % (pct, args.max_divergence))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
