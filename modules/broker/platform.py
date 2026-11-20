ID = "broker"
CHANNEL = "data_broker"
DISPLAY_NAME = "Aggregate (consumer data broker dossier)"
MODEL_ROLE = "records"
NEEDS_HANDLES = False

SOURCE_FIELDS = [
    "name_first", "name_last", "dob", "street_address", "unit",
    "city", "state", "zip", "phone", "email", "party",
]

APPENDED_FIELDS = ["employer", "occupation_title"]

APPEND_BASE_PRESENCE = {"employer": 0.45, "occupation_title": 0.58}

INFERRED_FIELDS = [
    "age_range", "income_bracket", "education_level",
    "marital_status", "homeowner_status", "household_size",
]

INFER_BASE_PRESENCE = {
    "age_range": 0.92,
    "income_bracket": 0.78,
    "education_level": 0.61,
    "marital_status": 0.70,
    "homeowner_status": 0.84,
    "household_size": 0.66,
}

FIELD_WEIGHT = {
    "name_first": 1.3,
    "name_last": 1.6,
    "dob": 0.6,
    "street_address": 1.8,
    "unit": 1.2,
    "city": 1.0,
    "state": 0.3,
    "zip": 0.7,
    "phone": 0.9,
    "email": 1.1,
    "employer": 1.4,
    "occupation_title": 0.8,
    "party": 0.2,
}

FIELD_CORRUPTORS = {
    "name_first": [(0.30, "cate_val"), (0.24, "edit"), (0.20, "phonetic"),
                   (0.16, "keyboard"), (0.06, "ocr"), (0.04, "miss")],
    "name_last": [(0.24, "cate_val"), (0.24, "edit"), (0.26, "phonetic"),
                  (0.14, "keyboard"), (0.08, "ocr"), (0.04, "miss")],
    "dob": [(0.45, "edit"), (0.25, "keyboard"), (0.20, "ocr"), (0.10, "miss")],
    "street_address": [(0.28, "edit"), (0.20, "abbrev"), (0.16, "word"),
                       (0.16, "keyboard"), (0.12, "ocr"), (0.05, "phonetic"),
                       (0.03, "miss")],
    "unit": [(0.40, "edit"), (0.25, "ocr"), (0.20, "keyboard"), (0.15, "miss")],
    "city": [(0.30, "edit"), (0.22, "phonetic"), (0.18, "keyboard"),
             (0.15, "word"), (0.10, "ocr"), (0.05, "miss")],
    "state": [(0.65, "cate_val"), (0.35, "keyboard")],
    "zip": [(0.40, "edit"), (0.35, "ocr"), (0.15, "keyboard"), (0.10, "miss")],
    "phone": [(0.45, "edit"), (0.25, "ocr"), (0.15, "keyboard"), (0.15, "miss")],
    "email": [(0.35, "edit"), (0.25, "keyboard"), (0.20, "ocr"),
              (0.10, "phonetic"), (0.10, "miss")],
    "employer": [(0.30, "edit"), (0.22, "word"), (0.18, "abbrev"),
                 (0.14, "keyboard"), (0.10, "ocr"), (0.06, "miss")],
    "occupation_title": [(0.35, "edit"), (0.25, "word"), (0.20, "phonetic"),
                         (0.20, "miss")],
    "party": [(0.60, "edit"), (0.40, "miss")],
}

FIELD_TABLE = {
    "name_first": "NICKNAMES",
    "name_last": "SURNAME_VARIANTS",
    "state": "STATE_VARIANTS",
}

LOCAL_PART_ONLY = ("email",)

MAX_SHIFT = {
    "age_range": 2,
    "income_bracket": 2,
    "education_level": 2,
    "homeowner_status": 1,
    "household_size": 2,
}

NUMERIC_FIELDS = ("zip", "phone", "dob")

SWAP_PAIRS = [("name_first", "name_last", 0.04),
              ("street_address", "unit", 0.08)]

MAX_MOD_PER_FIELD = 2
FIELD_P_MAX = 0.85

CONFIDENCE_FLOOR = 0.35
CONFIDENCE_SPAN = 0.60
CONFIDENCE_MIN = 0.05
CONFIDENCE_MAX = 0.99
