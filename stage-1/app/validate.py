"""Body and query validation for the Exposure service (stage 1).

Pure, standard library only, no imports from other app files.
Every function takes parsed JSON of any type and returns the same object
unchanged (versions stay strings) or raises Invalid with a human message.
Only shape rules live here (spec §3, §4, §5-§10, §12). Anything that needs
state (unknown team, unreleased version, existing ids) is the caller's job.
"""
import re

__all__ = [
    "Invalid", "validate_reset", "validate_token", "validate_release",
    "validate_advisory", "validate_exploited", "validate_scan",
    "validate_change", "validate_plan", "parse_exposures_query",
    "valid_idempotency_key", "is_version", "is_id", "is_package",
]


class Invalid(Exception):
    """Raised for any 422 validation_failed. str(exc) is the human message."""


# §3: three non-negative integers of at most 9 digits, no leading zero, nothing else.
_NUM = r"(?:0|[1-9][0-9]{0,8})"
_VERSION_RE = re.compile(_NUM + r"\." + _NUM + r"\." + _NUM)
_PACKAGE_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")


def is_version(v):
    return isinstance(v, str) and _VERSION_RE.fullmatch(v) is not None


def is_package(v):
    return isinstance(v, str) and _PACKAGE_RE.fullmatch(v) is not None


def is_id(v):
    return isinstance(v, str) and _ID_RE.fullmatch(v) is not None


def _vtuple(v):
    return tuple(int(p) for p in v.split("."))


# ---- generic helpers -------------------------------------------------------

def _obj(value, where, required, optional=()):
    if not isinstance(value, dict):
        raise Invalid("%s must be an object" % where)
    allowed = set(required) | set(optional)
    for k in value:
        if k not in allowed:
            raise Invalid("%s has a field that is not allowed: %r" % (where, k))
    for k in required:
        if k not in value:
            raise Invalid("%s is missing field %r" % (where, k))
    return value


def _int(value, where, lo=None, hi=None):
    # bool is a subclass of int in Python but is not an integer in JSON.
    if isinstance(value, bool) or not isinstance(value, int):
        raise Invalid("%s must be an integer" % where)
    if lo is not None and value < lo:
        raise Invalid("%s must be at least %d" % (where, lo))
    if hi is not None and value > hi:
        raise Invalid("%s must be at most %d" % (where, hi))
    return value


def _day(body):
    _int(body["day"], "day", lo=0)


def _version(value, where):
    if not is_version(value):
        raise Invalid("%s must be a version MAJOR.MINOR.PATCH" % where)


def _package(value, where):
    if not is_package(value):
        raise Invalid("%s must be a package name matching ^[a-z0-9][a-z0-9-]{0,63}$" % where)


def _id(value, where):
    if not is_id(value):
        raise Invalid("%s must be an id matching ^[A-Za-z0-9_.:-]{1,64}$" % where)


def _token(value, where):
    if not isinstance(value, str) or value == "":
        raise Invalid("%s must be a non-empty string" % where)


def _windows(value, where):
    if not isinstance(value, list) or not value:
        raise Invalid("%s must be a non-empty list" % where)
    seen = set()
    for i, w in enumerate(value):
        _int(w, "%s[%d]" % (where, i), lo=0, hi=6)
        if w in seen:
            raise Invalid("%s has %d more than once" % (where, w))
        seen.add(w)


def _list(value, where):
    if not isinstance(value, list):
        raise Invalid("%s must be a list" % where)
    return value


# ---- bodies ----------------------------------------------------------------

def validate_reset(body):
    """§4 reset body. Ids unique; all tokens distinct across teams/feed/scanner/ops;
    every deployment's team_id is a listed team."""
    _obj(body, "body", ("teams", "deployments", "feed_token", "scanner_token", "ops_token"))
    tokens = set()

    def take(tok, where):
        _token(tok, where)
        if tok in tokens:
            raise Invalid("%s repeats a token already used" % where)
        tokens.add(tok)

    team_ids = set()
    for i, t in enumerate(_list(body["teams"], "teams")):
        w = "teams[%d]" % i
        _obj(t, w, ("team_id", "token"))
        _id(t["team_id"], w + ".team_id")
        if t["team_id"] in team_ids:
            raise Invalid("%s.team_id %r is listed twice" % (w, t["team_id"]))
        team_ids.add(t["team_id"])
        take(t["token"], w + ".token")
    for name in ("feed_token", "scanner_token", "ops_token"):
        take(body[name], name)
    dep_ids = set()
    for i, d in enumerate(_list(body["deployments"], "deployments")):
        w = "deployments[%d]" % i
        _obj(d, w, ("deployment_id", "team_id", "criticality", "windows"))
        _id(d["deployment_id"], w + ".deployment_id")
        if d["deployment_id"] in dep_ids:
            raise Invalid("%s.deployment_id %r is listed twice" % (w, d["deployment_id"]))
        dep_ids.add(d["deployment_id"])
        _id(d["team_id"], w + ".team_id")
        if d["team_id"] not in team_ids:
            raise Invalid("%s.team_id %r is not a listed team" % (w, d["team_id"]))
        _int(d["criticality"], w + ".criticality", lo=1, hi=5)
        _windows(d["windows"], w + ".windows")
    return body


def validate_token(body):
    """§5 POST /tokens, ruling R3: token, day and exactly one of role ("feed"|"scanner")
    or team_id. Unknown team is a state check (404), not here."""
    _obj(body, "body", ("token", "day"), ("role", "team_id"))
    _token(body["token"], "token")
    _day(body)
    has_role, has_team = "role" in body, "team_id" in body
    if has_role == has_team:
        raise Invalid("body must name exactly one of role and team_id")
    if has_role and body["role"] not in ("feed", "scanner"):
        raise Invalid("role must be \"feed\" or \"scanner\"")
    if has_team:
        _id(body["team_id"], "team_id")
    return body


def validate_release(body):
    """§6 POST /releases."""
    _obj(body, "body", ("package", "version", "day"))
    _package(body["package"], "package")
    _version(body["version"], "version")
    _day(body)
    return body


def validate_advisory(body):
    """§7 POST /advisories. 1-10 ranges; introduced older than fixed when both set."""
    _obj(body, "body", ("advisory_id", "package", "ranges", "severity", "likelihood", "day"))
    _id(body["advisory_id"], "advisory_id")
    _package(body["package"], "package")
    ranges = _list(body["ranges"], "ranges")
    if not 1 <= len(ranges) <= 10:
        raise Invalid("ranges must hold 1 to 10 ranges")
    for i, r in enumerate(ranges):
        w = "ranges[%d]" % i
        _obj(r, w, ("introduced", "fixed"))
        for k in ("introduced", "fixed"):
            if r[k] is not None:
                _version(r[k], "%s.%s" % (w, k))
        if r["introduced"] is not None and r["fixed"] is not None:
            if not _vtuple(r["introduced"]) < _vtuple(r["fixed"]):
                raise Invalid("%s.introduced must be older than %s.fixed" % (w, w))
    _int(body["severity"], "severity", lo=0, hi=100)
    _int(body["likelihood"], "likelihood", lo=0, hi=1000)
    _day(body)
    return body


def validate_exploited(body):
    """§7 POST /advisories/{id}/exploited."""
    _obj(body, "body", ("day",))
    _day(body)
    return body


def validate_scan(body):
    """§8 POST /deployments/{id}/scans. A package listed twice is invalid.
    Unreleased package/version is a state check (409 unknown_release), not here."""
    _obj(body, "body", ("day", "packages"))
    _day(body)
    seen = set()
    for i, p in enumerate(_list(body["packages"], "packages")):
        w = "packages[%d]" % i
        _obj(p, w, ("package", "version"))
        _package(p["package"], w + ".package")
        _version(p["version"], w + ".version")
        if p["package"] in seen:
            raise Invalid("package %r is listed twice" % p["package"])
        seen.add(p["package"])
    return body


def validate_change(body):
    """§8 POST /deployments/{id}/changes: day and at least one of criticality, windows."""
    _obj(body, "body", ("day",), ("criticality", "windows"))
    _day(body)
    if "criticality" not in body and "windows" not in body:
        raise Invalid("body must carry at least one of criticality and windows")
    if "criticality" in body:
        _int(body["criticality"], "criticality", lo=1, hi=5)
    if "windows" in body:
        _windows(body["windows"], "windows")
    return body


def validate_plan(body):
    """§10 POST /plans."""
    _obj(body, "body", ("day", "slots"))
    _day(body)
    _int(body["slots"], "slots", lo=0, hi=1000)
    return body


# ---- query and headers -----------------------------------------------------

def parse_exposures_query(params):
    """§9 GET /exposures query. params as from urllib.parse.parse_qs(keep_blank_values=True).

    Returns {"deployment_id": str|None, "limit": int, "after": (dep_id, adv_id)|None}.
    deployment_id is returned as given; whether it exists (404) is the caller's check.
    Unknown parameters and repeated parameters are invalid.
    """
    if not isinstance(params, dict):
        raise Invalid("query must be a mapping")
    out = {"deployment_id": None, "limit": 100, "after": None}
    for k, vals in params.items():
        if k not in ("deployment_id", "limit", "after"):
            raise Invalid("unknown query parameter %r" % k)
        if isinstance(vals, str):
            vals = [vals]
        if not isinstance(vals, list) or len(vals) != 1 or not isinstance(vals[0], str):
            raise Invalid("query parameter %r must be given once" % k)
        v = vals[0]
        if k == "deployment_id":
            out["deployment_id"] = v
        elif k == "limit":
            if not (v.isascii() and v.isdigit()):
                raise Invalid("limit must be an integer from 1 to 500")
            n = int(v)
            if not 1 <= n <= 500:
                raise Invalid("limit must be an integer from 1 to 500")
            out["limit"] = n
        else:
            parts = v.split("/")
            if len(parts) != 2 or not is_id(parts[0]) or not is_id(parts[1]):
                raise Invalid("after must be <deployment_id>/<advisory_id>")
            out["after"] = (parts[0], parts[1])
    return out


def valid_idempotency_key(value):
    """§12: Idempotency-Key of 1 to 200 characters."""
    return isinstance(value, str) and 1 <= len(value) <= 200


# ---- self-test -------------------------------------------------------------

def _selftest():
    import copy

    def ok(fn, body):
        snap = copy.deepcopy(body)
        assert fn(body) is body, (fn.__name__, body)
        assert body == snap

    def bad(fn, body):
        try:
            fn(body)
        except Invalid:
            return
        raise AssertionError("%s accepted %r" % (fn.__name__, body))

    # versions
    for v in ("0.0.0", "1.2.3", "1.10.0", "999999999.0.1"):
        assert is_version(v), v
    for v in ("01.0.0", "1.0", "1.0.0.0", "1.0.0 ", " 1.0.0", "1.0.0\n", "a.b.c",
              "1000000000.0.0", "-1.0.0", "+1.0.0", "1..0", "", "\u0661.0.0", 1, None):
        assert not is_version(v), v
    assert is_package("libz") and is_package("0-a") and not is_package("-a")
    assert not is_package("Libz") and not is_package("a" * 65) and is_package("a" * 64)
    assert is_id("A1.b:c-d_e") and not is_id("a/b") and not is_id("") and not is_id("a" * 65)

    reset = {"teams": [{"team_id": "t1", "token": "tt"}],
             "deployments": [{"deployment_id": "d1", "team_id": "t1", "criticality": 3,
                              "windows": [0, 3]}],
             "feed_token": "f", "scanner_token": "s", "ops_token": "o"}
    ok(validate_reset, reset)
    ok(validate_reset, {"teams": [], "deployments": [], "feed_token": "f",
                        "scanner_token": "s", "ops_token": "o"})
    for mut in (
        lambda b: b.update(extra=1),
        lambda b: b.pop("ops_token"),
        lambda b: b.update(ops_token="f"),
        lambda b: b.update(ops_token="tt"),
        lambda b: b.update(ops_token=""),
        lambda b: b["teams"].append({"team_id": "t1", "token": "x"}),
        lambda b: b["teams"][0].update(x=1),
        lambda b: b["deployments"][0].update(team_id="t9"),
        lambda b: b["deployments"][0].update(criticality=True),
        lambda b: b["deployments"][0].update(criticality=6),
        lambda b: b["deployments"][0].update(criticality=3.0),
        lambda b: b["deployments"][0].update(windows=[]),
        lambda b: b["deployments"][0].update(windows=[1, 1]),
        lambda b: b["deployments"][0].update(windows=[7]),
        lambda b: b["deployments"].append(dict(b["deployments"][0])),
        lambda b: b["deployments"][0].update(deployment_id="a/b"),
    ):
        b = copy.deepcopy(reset)
        mut(b)
        bad(validate_reset, b)
    for b in (None, [], "x", 1, True):
        for fn in (validate_reset, validate_token, validate_release, validate_advisory,
                   validate_exploited, validate_scan, validate_change, validate_plan):
            bad(fn, b)

    ok(validate_token, {"team_id": "t1", "token": "n", "day": 12})
    ok(validate_token, {"role": "feed", "token": "n", "day": 0})
    ok(validate_token, {"role": "scanner", "token": "n", "day": 0})
    for b in ({"token": "n", "day": 1}, {"role": "ops", "token": "n", "day": 1},
              {"role": "feed", "team_id": "t1", "token": "n", "day": 1},
              {"team_id": "t1", "token": "", "day": 1}, {"team_id": "t1", "day": 1},
              {"team_id": "t1", "token": "n", "day": -1},
              {"team_id": "t1", "token": "n", "day": 1, "x": 1},
              {"role": "feed", "token": 5, "day": 1}):
        bad(validate_token, b)

    ok(validate_release, {"package": "libz", "version": "1.2.0", "day": 0})
    for b in ({"package": "libz", "version": "1.2", "day": 0},
              {"package": "LibZ", "version": "1.2.0", "day": 0},
              {"package": "libz", "version": "1.2.0", "day": False},
              {"package": "libz", "version": "1.2.0"},
              {"package": "libz", "version": "1.2.0", "day": 0, "note": ""}):
        bad(validate_release, b)

    adv = {"advisory_id": "A1", "package": "libz",
           "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
           "severity": 75, "likelihood": 120, "day": 3}
    ok(validate_advisory, adv)
    ok(validate_advisory, dict(adv, ranges=[{"introduced": None, "fixed": None}] * 10))
    for mut in (
        lambda b: b.update(ranges=[]),
        lambda b: b.update(ranges=[{"introduced": None, "fixed": None}] * 11),
        lambda b: b.update(ranges=[{"introduced": "1.2.0", "fixed": "1.2.0"}]),
        lambda b: b.update(ranges=[{"introduced": "1.10.0", "fixed": "1.9.0"}]),
        lambda b: b.update(ranges=[{"introduced": "1.0.0"}]),
        lambda b: b.update(ranges=[{"introduced": "1.0.0", "fixed": None, "x": 1}]),
        lambda b: b.update(ranges=[{"introduced": "1.0", "fixed": None}]),
        lambda b: b.update(ranges={"introduced": None, "fixed": None}),
        lambda b: b.update(severity=101),
        lambda b: b.update(severity=True),
        lambda b: b.update(likelihood=1001),
        lambda b: b.update(likelihood=-1),
        lambda b: b.update(advisory_id=""),
        lambda b: b.update(published_day=3),
    ):
        b = copy.deepcopy(adv)
        mut(b)
        bad(validate_advisory, b)
    ok(validate_advisory, dict(adv, ranges=[{"introduced": "1.9.0", "fixed": "1.10.0"}]))

    ok(validate_exploited, {"day": 9})
    bad(validate_exploited, {"day": 9, "advisory_id": "A1"})
    bad(validate_exploited, {})

    ok(validate_scan, {"day": 4, "packages": []})
    ok(validate_scan, {"day": 4, "packages": [{"package": "libz", "version": "1.0.0"},
                                              {"package": "zlib", "version": "1.0.0"}]})
    bad(validate_scan, {"day": 4, "packages": [{"package": "libz", "version": "1.0.0"},
                                               {"package": "libz", "version": "1.1.0"}]})
    bad(validate_scan, {"day": 4, "packages": [{"package": "libz"}]})
    bad(validate_scan, {"day": 4, "packages": [{"package": "libz", "version": "1.0.0", "x": 0}]})
    bad(validate_scan, {"day": 4})
    bad(validate_scan, {"day": 4, "packages": None})

    ok(validate_change, {"day": 20, "criticality": 5, "windows": [1, 4]})
    ok(validate_change, {"day": 20, "windows": [6]})
    ok(validate_change, {"day": 20, "criticality": 1})
    bad(validate_change, {"day": 20})
    bad(validate_change, {"day": 20, "criticality": 0})
    bad(validate_change, {"day": 20, "criticality": None})
    bad(validate_change, {"day": 20, "windows": []})
    bad(validate_change, {"day": 20, "team_id": "t1", "criticality": 2})

    ok(validate_plan, {"day": 7, "slots": 0})
    ok(validate_plan, {"day": 7, "slots": 1000})
    bad(validate_plan, {"day": 7, "slots": 1001})
    bad(validate_plan, {"day": 7})
    bad(validate_plan, {"day": 7, "slots": "3"})

    q = parse_exposures_query
    assert q({}) == {"deployment_id": None, "limit": 100, "after": None}
    assert q({"limit": ["500"], "after": ["d1/A1"], "deployment_id": ["d1"]}) == \
        {"deployment_id": "d1", "limit": 500, "after": ("d1", "A1")}
    for p in ({"limit": ["0"]}, {"limit": ["501"]}, {"limit": ["x"]}, {"limit": ["-1"]},
              {"limit": [""]}, {"limit": ["1", "2"]}, {"after": ["d1"]},
              {"after": ["d1/A1/x"]}, {"after": ["/A1"]}, {"after": ["d1/"]},
              {"after": ["d 1/A1"]}, {"page": ["1"]}):
        try:
            q(p)
        except Invalid:
            continue
        raise AssertionError("query accepted %r" % (p,))

    assert valid_idempotency_key("k") and valid_idempotency_key("k" * 200)
    assert not valid_idempotency_key("") and not valid_idempotency_key("k" * 201)
    assert not valid_idempotency_key(None)
    print("validate.py self-test: OK")


if __name__ == "__main__":
    _selftest()
