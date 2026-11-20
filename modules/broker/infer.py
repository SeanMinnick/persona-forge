import math

import vocab

from . import platform
from . import timeline

TAU_FLOOR = 0.45
TAU_SCALE = 1.10

AGE_BAND_MIN = 18
AGE_BAND_WIDTH = 5
AGE_BAND_TOP = 85

NOMINAL_RATE = 0.85

CHILD_LAMBDA = {"married": 1.10, "divorced": 0.60, "widowed": 0.35,
                "in a relationship": 0.15, "single": 0.08,
                "it's complicated": 0.10}

PARTNER_SIZE = {"married": 2, "in a relationship": 1, "divorced": 1,
                "widowed": 1, "single": 1, "it's complicated": 1}

HOUSEHOLD_MAX = 8

OWN_INCOME_W = 0.50
OWN_AGE_W = 0.30
OWN_MARRIED_W = 0.20
OWN_AGE_REF = 65.0

INCOME_SCORE = {"low": 0.0, "middle": 0.5, "high": 1.0}


def tau(accuracy):
    return TAU_FLOOR + TAU_SCALE * (1.0 - accuracy)


def displace(i, n, accuracy, rng, max_shift=None):
    if n <= 1:
        return 0
    t = tau(accuracy)
    lo = 0 if max_shift is None else max(0, i - max_shift)
    hi = n - 1 if max_shift is None else min(n - 1, i + max_shift)
    span = list(range(lo, hi + 1))
    w = [math.exp(-abs(j - i) / t) for j in span]
    total = sum(w)
    r = rng.random() * total
    acc = 0.0
    for j, x in zip(span, w):
        acc += x
        if r < acc:
            return j
    return span[-1]


def age_bands():
    out = []
    lo = AGE_BAND_MIN
    while lo < AGE_BAND_TOP:
        out.append("%d-%d" % (lo, lo + AGE_BAND_WIDTH - 1))
        lo += AGE_BAND_WIDTH
    out.append("%d+" % AGE_BAND_TOP)
    return out


BANDS = age_bands()


def age_band_index(age):
    if age >= AGE_BAND_TOP:
        return len(BANDS) - 1
    return max(0, min(len(BANDS) - 1, int((age - AGE_BAND_MIN) // AGE_BAND_WIDTH)))


def _owner_index(persona, age_at_record):
    level = persona["attributes"].get("income_level", "middle")
    inc = INCOME_SCORE.get(level, 0.5)
    status = persona["attributes"].get("relationship_status", "single")
    married = 1.0 if status == "married" else 0.0
    age_n = min(1.0, max(0.0, (age_at_record - timeline.ADULT_AGE)
                         / (OWN_AGE_REF - timeline.ADULT_AGE)))
    score = OWN_INCOME_W * inc + OWN_AGE_W * age_n + OWN_MARRIED_W * married
    return max(0, min(len(vocab.HOMEOWNER_STATUS) - 1,
                      int(round(score * (len(vocab.HOMEOWNER_STATUS) - 1)))))


HOUSEHOLD_LADDER = [str(k) for k in range(1, HOUSEHOLD_MAX + 1)]

LADDER = {
    "age_range": BANDS,
    "income_bracket": vocab.INCOME_BRACKETS,
    "education_level": vocab.EDUCATION_LADDER,
    "homeowner_status": vocab.HOMEOWNER_STATUS,
    "household_size": HOUSEHOLD_LADDER,
}

TRUE_INDEX = {
    "age_range":
        lambda p, age, hh: age_band_index(age),
    "income_bracket":
        lambda p, age, hh: vocab.INCOME_LEVEL_TO_BRACKET.get(
            p["attributes"].get("income_level", "middle"), 3),
    "education_level":
        lambda p, age, hh: timeline.education_level(
            p["attributes"].get("education", "High School Diploma")),
    "homeowner_status":
        lambda p, age, hh: _owner_index(p, age),
    "household_size":
        lambda p, age, hh: hh - 1,
}

ORDINAL_FIELDS = tuple(f for f in platform.INFERRED_FIELDS if f in LADDER)
NOMINAL_FIELDS = tuple(f for f in platform.INFERRED_FIELDS if f not in LADDER)


def _true_index(field, persona, age, household):
    ladder = LADDER[field]
    i = TRUE_INDEX[field](persona, age, household)
    return max(0, min(len(ladder) - 1, int(i)))


def ordinal(field, persona, age, household, accuracy, rng):
    ladder = LADDER[field]
    i = _true_index(field, persona, age, household)
    j = displace(i, len(ladder), accuracy, rng, platform.MAX_SHIFT.get(field))
    return ladder[j], ladder[i]


def ordinal_truth(field, persona, age, household):
    return LADDER[field][_true_index(field, persona, age, household)]


def marital_truth(persona):
    status = persona["attributes"].get("relationship_status", "single")
    return vocab.MARITAL_CODES.get(status, "Single")


def marital_status(persona, accuracy, rng):
    true = marital_truth(persona)
    if rng.random() < (1.0 - accuracy) * NOMINAL_RATE:
        others = [m for m in vocab.MARITAL_LADDER if m != true]
        return rng.choice(others), true
    return true, true


def truth(field, persona, age, household):
    if field in LADDER:
        return ordinal_truth(field, persona, age, household)
    if field == "marital_status":
        return marital_truth(persona)
    return ""


def household_truth(persona, rng):
    status = persona["attributes"].get("relationship_status", "single")
    base = PARTNER_SIZE.get(status, 1)
    lam = CHILD_LAMBDA.get(status, 0.1)
    kids = 0
    p = math.exp(-lam)
    cdf = p
    u = rng.random()
    while u > cdf and kids < HOUSEHOLD_MAX:
        kids += 1
        p *= lam / kids
        cdf += p
    return max(1, min(HOUSEHOLD_MAX, base + kids))


def occupation_truth(persona):
    return persona["attributes"].get("occupation", "")


def occupation_title(persona, accuracy, rng):
    occ = occupation_truth(persona)
    if rng.random() >= (1.0 - accuracy) * NOMINAL_RATE:
        return occ, occ
    fam = vocab.OCCUPATION_TO_FAMILY.get(occ)
    pool = [o for o in vocab.OCCUPATION_FAMILIES.get(fam, []) if o != occ]
    if not pool:
        return occ, occ
    return rng.choice(pool), occ


def party_truth(persona, rng):
    return rng.choice(vocab.PARTY_CODES)
