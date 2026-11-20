import vocab

INSERT_PROB = 0.35
DELETE_PROB = 0.20
SUBSTITUTE_PROB = 0.30
TRANSPOSE_PROB = 0.15

POS_MU = 0.75
POS_SIGMA = 0.25
POS_TRIES = 12

ROW_PROB = 0.5

MERGE_PROB = 0.45
SPLIT_MIN = 4

ALPHA = "abcdefghijklmnopqrstuvwxyz"
DIGITS = "0123456789"


def pos_normal(n, rng):
    if n <= 1:
        return 0
    mu = POS_MU * n
    sigma = max(1.0, POS_SIGMA * n)
    for _ in range(POS_TRIES):
        p = int(rng.gauss(mu, sigma))
        if 0 <= p < n:
            return p
    return min(n - 1, max(0, int(mu)))


def miss_val(value, rng, table=None, charset=None):
    return ""


def val_edit(value, rng, table=None, charset=None):
    n = len(value)
    if n == 0:
        return value
    pool = charset or ALPHA
    ops = [("insert", INSERT_PROB), ("delete", DELETE_PROB),
           ("substitute", SUBSTITUTE_PROB), ("transpose", TRANSPOSE_PROB)]
    total = sum(w for _, w in ops)
    r = rng.random() * total
    op = ops[-1][0]
    acc = 0.0
    for name, w in ops:
        acc += w
        if r < acc:
            op = name
            break
    idx = [i for i, ch in enumerate(value) if ch in pool or ch.lower() in pool]
    if not idx:
        return value
    p = idx[pos_normal(len(idx), rng)]
    if op == "insert":
        return value[:p] + rng.choice(pool) + value[p:]
    if op == "delete":
        if n == 1:
            return value
        return value[:p] + value[p + 1:]
    if op == "substitute":
        ch = rng.choice(pool)
        if value[p].isupper():
            ch = ch.upper()
        return value[:p] + ch + value[p + 1:]
    if len(idx) < 2:
        return value
    q = idx[min(idx.index(p) + 1, len(idx) - 1)]
    if q == p:
        return value
    out = list(value)
    out[p], out[q] = out[q], out[p]
    return "".join(out)


def _key_pos(ch):
    for r, row in enumerate(vocab.KEYBOARD_ROWS):
        c = row.find(ch)
        if c >= 0:
            return r, c
    return None


def _key_neighbours(ch, rng):
    low = ch.lower()
    at = _key_pos(low)
    if at is None:
        return []
    r, c = at
    row = vocab.KEYBOARD_ROWS[r]
    same_row = [row[c + d] for d in (-1, 1) if 0 <= c + d < len(row)]
    same_col = []
    for d in (-1, 1):
        if 0 <= r + d < len(vocab.KEYBOARD_ROWS):
            other = vocab.KEYBOARD_ROWS[r + d]
            if c < len(other):
                same_col.append(other[c])
    if same_row and (not same_col or rng.random() < ROW_PROB):
        return same_row
    return same_col or same_row


def val_keyboard(value, rng, table=None, charset=None):
    idx = [i for i, ch in enumerate(value) if _key_pos(ch.lower()) is not None]
    if charset:
        idx = [i for i in idx if value[i] in charset]
    if not idx:
        return value
    i = idx[pos_normal(len(idx), rng)]
    opts = _key_neighbours(value[i], rng)
    if charset:
        opts = [c for c in opts if c in charset]
    if not opts:
        return value
    ch = rng.choice(opts)
    if value[i].isupper():
        ch = ch.upper()
    return value[:i] + ch + value[i + 1:]


def _ocr_candidates(value, charset=None):
    out = []
    for a, b in vocab.OCR_PAIRS:
        for src, dst in ((a, b), (b, a)):
            if charset and any(c not in charset for c in dst):
                continue
            start = 0
            while True:
                i = value.find(src, start)
                if i < 0:
                    break
                out.append((i, src, dst))
                start = i + 1
    return out


def val_ocr(value, rng, table=None, charset=None):
    cands = _ocr_candidates(value, charset)
    if not cands:
        return value
    i, src, dst = cands[rng.randrange(len(cands))]
    return value[:i] + dst + value[i + len(src):]


def _pos_ok(cond, i, plen, n):
    if cond == "START":
        return i == 0
    if cond == "END":
        return i + plen == n
    if cond == "MIDDLE":
        return i > 0 and i + plen < n
    return True


def val_phonetic(value, rng, table=None, charset=None):
    low = value.lower()
    n = len(low)
    cands = []
    for cond, pat, sub in vocab.PHONETIC_RULES:
        start = 0
        while True:
            i = low.find(pat, start)
            if i < 0:
                break
            if _pos_ok(cond, i, len(pat), n):
                cands.append((i, pat, sub))
            start = i + 1
    if not cands:
        return value
    i, pat, sub = cands[rng.randrange(len(cands))]
    if value[i].isupper() and sub:
        sub = sub[0].upper() + sub[1:]
    out = value[:i] + sub + value[i + len(pat):]
    return out if out.strip() else value


def cate_val(value, rng, table=None, charset=None):
    if not table:
        return value
    opts = table.get(value)
    if not opts:
        for k, v in table.items():
            if k.lower() == value.lower():
                opts = v
                break
    if not opts:
        return value
    return rng.choice(opts)


def val_word(value, rng, table=None, charset=None):
    toks = value.split(" ")
    if len(toks) > 1 and rng.random() < MERGE_PROB:
        i = rng.randrange(len(toks) - 1)
        return " ".join(toks[:i] + [toks[i] + toks[i + 1]] + toks[i + 2:])
    long_ix = [i for i, t in enumerate(toks) if len(t) >= SPLIT_MIN]
    if not long_ix:
        return value
    i = rng.choice(long_ix)
    t = toks[i]
    c = rng.randrange(2, len(t) - 1)
    toks[i] = t[:c] + " " + t[c:]
    return " ".join(toks)


def val_abbrev(value, rng, table=None, charset=None):
    pairs = []
    for full, short in vocab.STREET_TYPE_ABBREV.items():
        if full == short:
            continue
        if value.endswith(" " + full):
            pairs.append((full, short))
        elif value.endswith(" " + short):
            pairs.append((short, full))
    if not pairs:
        return value
    src, dst = rng.choice(pairs)
    return value[: len(value) - len(src)] + dst


CORRUPTORS = {
    "miss": miss_val,
    "edit": val_edit,
    "keyboard": val_keyboard,
    "ocr": val_ocr,
    "phonetic": val_phonetic,
    "cate_val": cate_val,
    "word": val_word,
    "abbrev": val_abbrev,
}


def pick(mixture, rng):
    total = sum(w for w, _ in mixture)
    r = rng.random() * total
    acc = 0.0
    for w, name in mixture:
        acc += w
        if r < acc:
            return name
    return mixture[-1][1]


def apply(name, value, rng, table=None, charset=None):
    fn = CORRUPTORS.get(name)
    if fn is None:
        return value
    return fn(str(value), rng, table, charset)


def swap_fields(record, a, b):
    record[a], record[b] = record[b], record[a]
