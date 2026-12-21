#!/usr/bin/env python3
"""Differential test of two domain.py files (builder vs rival) plus the referee's
own reading of stage-1.md (reference below, written from the spec text only).

usage: diff_domain.py [A_PATH] [B_PATH] [--n N] [--seed S] [--plan-exact-b 0|1]
Exit 0 only when: A == B == reference on the pure functions, A.make_plan == reference
section-14 policy, and every plan from A and B obeys rules 3 and 4 of section 1.
"""
import copy, importlib.util, os, random, re, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

# ---------------- referee reference (spec sections 3, 9, 11, 14) ----------------
_V = re.compile(r"\A(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\Z")
_ASCII = set("0123456789.")

def ref_parse_version(t):
    if not isinstance(t, str) or not set(t) <= _ASCII or not _V.match(t):
        raise ValueError(t)
    return tuple(int(x) for x in t.split("."))

def ref_in_ranges(v, ranges):
    return any((i is None or v >= i) and (f is None or v < f) for i, f in ranges)

def ref_fix_by(opened, sev):
    return opened + (7 if sev >= 90 else 30 if sev >= 70 else 90 if sev >= 40 else 180)

def ref_weight(crit, sev, exploited_day, fix_by, d):
    return crit * sev * (10 if exploited_day is not None and exploited_day <= d else 1) * (5 if d > fix_by else 1)

def vstr(v):
    return "%d.%d.%d" % tuple(v)

def ref_make_plan(day, slots, deployments, releases, advisories, exposures):
    cands = []
    for (dep_id, adv_id), ex in exposures.items():
        dep = deployments[dep_id]; adv = advisories[adv_id]
        if day % 7 not in dep["windows"]:
            continue
        cur = dep["packages"].get(adv["package"])
        if cur is None:
            continue
        newer = [v for v in releases.get(adv["package"], []) if v > cur and not ref_in_ranges(v, adv["ranges"])]
        if not newer:
            continue
        w = ref_weight(dep["criticality"], adv["severity"], adv["exploited_day"], ex["fix_by"], day)
        cands.append((-w, dep_id, adv_id, min(newer)))
    cands.sort()
    plan, seen = [], set()
    for _, dep_id, adv_id, v in cands:
        if len(plan) >= slots:
            break
        pkg = advisories[adv_id]["package"]
        if (dep_id, pkg) in seen:
            continue
        seen.add((dep_id, pkg))
        plan.append({"deployment_id": dep_id, "package": pkg, "version": vstr(v)})
    return plan

def check_rules(plan, day, slots, deployments, releases, advisories, exposures):
    """Return list of violations of rules 3 and 4 (section 1), read literally."""
    bad = []
    if not isinstance(plan, list):
        return ["plan is not a list"]
    seen = set()
    for u in plan:
        if not isinstance(u, dict) or set(u) != {"deployment_id", "package", "version"}:
            bad.append("bad upgrade shape %r" % (u,)); continue
        dep = deployments.get(u["deployment_id"])
        if dep is None:
            bad.append("unknown deployment %r" % (u,)); continue
        if day % 7 not in dep["windows"]:
            bad.append("rule 3: deployment outside window %r" % (u,))
        cur = dep["packages"].get(u["package"])
        if cur is None:
            bad.append("rule 3: package not run %r" % (u,)); continue
        try:
            v = ref_parse_version(u["version"])
        except ValueError:
            bad.append("version not a version string %r" % (u,)); continue
        if v not in releases.get(u["package"], []):
            bad.append("rule 3: not a released version %r" % (u,))
        if not v > cur:
            bad.append("rule 3: not newer than running %r" % (u,))
        k = (u["deployment_id"], u["package"])
        if k in seen:
            bad.append("rule 3: two upgrades for %r" % (k,))
        seen.add(k)
    if len(plan) > slots:
        bad.append("rule 3: %d upgrades > slots %d" % (len(plan), slots))
    if len(plan) < slots:
        for (dep_id, adv_id) in sorted(exposures):
            dep = deployments[dep_id]; adv = advisories[adv_id]; pkg = adv["package"]
            if day % 7 not in dep["windows"] or (dep_id, pkg) in seen or pkg not in dep["packages"]:
                continue
            cur = dep["packages"][pkg]
            if any(v > cur and not ref_in_ranges(v, adv["ranges"]) for v in releases.get(pkg, [])):
                bad.append("rule 4: %d < slots %d but upgrading %s/%s would close %s" % (len(plan), slots, dep_id, pkg, adv_id))
                break
    return bad

# ---------------- generators ----------------
def rand_version_text(r):
    k = r.random()
    if k < 0.45:
        return ".".join(str(r.choice([0, 1, 2, 9, 10, 11, 99, 100, 999999999, r.randrange(10**9)])) for _ in range(3))
    pool = ["", "1", "1.2", "1.2.3.4", "01.2.3", "1.02.3", "1.2.03", "0.0.0", "00.0.0", "1.2.3 ", " 1.2.3", "1.2.3\n",
            "1..3", ".1.2", "1.2.", "1.2.x", "v1.2.3", "1.2.3-rc1", "+1.2.3", "-1.2.3", "1.2.-3", "1,2,3",
            "1000000000.0.0", "0.1000000000.0", "0.0.1000000000", "999999999.999999999.999999999",
            "1.2.3\x00", "\u0661.2.3", "1.\u0662.3", "\uff11.2.3", "1.2.3\r", "1_0.2.3", "1e1.2.3", "0x1.2.3",
            "1.2.3.", "1 .2.3", "0.0.00", "0.0.0\n", "\n0.0.0", "1.2.³"]
    if k < 0.9:
        return r.choice(pool)
    return "".join(r.choice("0123456789. -a\n") for _ in range(r.randrange(0, 12)))

NON_STR = [None, 1, 1.2, True, ["1.2.3"], (1, 2, 3), b"1.2.3", {"v": 1}]

def small_v(r, hi=4):
    return (r.randrange(hi), r.randrange(hi), r.randrange(hi))

def rand_ranges(r, hi=4):
    out = []
    for _ in range(r.randrange(1, 4)):
        a, b = small_v(r, hi), small_v(r, hi)
        k = r.random()
        if k < 0.15: out.append((None, b))
        elif k < 0.3: out.append((a, None))
        elif k < 0.33: out.append((None, None))
        else:
            if a == b: b = (b[0], b[1], b[2] + 1)
            out.append((min(a, b), max(a, b)))
    return out

def rand_world(r):
    day = r.randrange(0, 60)
    pkgs = ["p%d" % i for i in range(r.randrange(1, 4))]
    releases = {}
    for p in pkgs:
        if r.random() < 0.9:
            releases[p] = sorted({small_v(r) for _ in range(r.randrange(1, 7))})
    ids = r.sample(["d1", "d10", "d2", "D1", "a", "B", "d-1", "d.1", "d:1", "d_1"], r.randrange(1, 5))
    deployments = {}
    for d in ids:
        pk = {p: r.choice(releases[p]) for p in pkgs if p in releases and r.random() < 0.8}
        wins = sorted(r.sample(range(7), r.randrange(1, 8)))
        if r.random() < 0.6 and day % 7 not in wins:
            wins = sorted(wins + [day % 7])
        deployments[d] = {"criticality": r.randrange(1, 6), "windows": wins, "packages": pk}
    advisories = {}
    for a in r.sample(["A1", "A10", "A2", "a1", "B", "Z-9", "A.1", "A:1", "0"], r.randrange(1, 6)):
        advisories[a] = {"package": r.choice(pkgs + ["ghost"]), "ranges": rand_ranges(r),
                         "severity": r.choice([0, 1, 39, 40, 50, 69, 70, 75, 89, 90, 100, 50, 50]),
                         "exploited_day": r.choice([None, None, day - 1, day, day + 1, 0])}
        if advisories[a]["exploited_day"] is not None and advisories[a]["exploited_day"] < 0:
            advisories[a]["exploited_day"] = 0
    exposures = {}
    for d, dep in deployments.items():
        for a, adv in advisories.items():
            cur = dep["packages"].get(adv["package"])
            if cur is not None and ref_in_ranges(cur, adv["ranges"]):
                opened = r.randrange(0, day + 1)
                fb = ref_fix_by(opened, adv["severity"])
                if r.random() < 0.3:  # exercise d == fix_by / d == fix_by+1 edges
                    fb = r.choice([day - 1, day, day + 1]); opened = fb - (ref_fix_by(0, adv["severity"]))
                exposures[(d, a)] = {"opened_day": opened, "fix_by": fb}
    slots = r.choice([0, 1, 1, 2, 3, 5, 1000])
    return [day, slots, deployments, releases, advisories, exposures]

def call_plan(fn, w):
    w = copy.deepcopy(w)
    try:
        return fn(*w)
    except Exception as e:  # noqa
        return "EXC %s: %s" % (type(e).__name__, e)

def consistent(w):
    day, slots, deps, rel, advs, exps = w
    want = set()
    for d, dep in deps.items():
        for a, adv in advs.items():
            cur = dep["packages"].get(adv["package"])
            if cur is not None and ref_in_ranges(cur, adv["ranges"]):
                want.add((d, a))
    return want == set(exps) and all(v in rel.get(p, []) for dep in deps.values() for p, v in dep["packages"].items())

def shrink(w, fails):
    """Greedy shrink of a world while fails(w) stays true and the world stays consistent."""
    def variants(w):
        day, slots, deps, rel, advs, exps = w
        for d in list(deps):
            n = copy.deepcopy(w); del n[2][d]
            n[5] = {k: v for k, v in n[5].items() if k[0] != d}; yield n
        for a in list(advs):
            n = copy.deepcopy(w); del n[4][a]
            n[5] = {k: v for k, v in n[5].items() if k[1] != a}; yield n
        for p in list(rel):
            for v in list(rel[p]):
                n = copy.deepcopy(w); n[3][p].remove(v); yield n
        for d in deps:
            for p in list(deps[d]["packages"]):
                n = copy.deepcopy(w); del n[2][d]["packages"][p]
                n[5] = {k: v for k, v in n[5].items() if not (k[0] == d and advs[k[1]]["package"] == p)}; yield n
        for a in advs:
            if len(advs[a]["ranges"]) > 1:
                for i in range(len(advs[a]["ranges"])):
                    n = copy.deepcopy(w); del n[4][a]["ranges"][i]; yield n
        if slots > 0:
            n = copy.deepcopy(w); n[1] = slots - 1; yield n
    changed = True
    while changed:
        changed = False
        for n in variants(w):
            if consistent(n) and fails(n):
                w = n; changed = True; break
    return w

def main():
    args = sys.argv[1:]
    opt = {"--n": "20000", "--seed": "1", "--plan-exact-b": "1"}
    pos = []
    i = 0
    while i < len(args):
        if args[i] in opt: opt[args[i]] = args[i + 1]; i += 2
        else: pos.append(args[i]); i += 1
    a_path = pos[0] if pos else os.path.join(ROOT, "stage-1", "app", "domain.py")
    b_path = pos[1] if len(pos) > 1 else os.path.join(ROOT, "oracle", "stage-1", "domain.py")
    A, B = load(a_path, "dom_a"), load(b_path, "dom_b")
    n, r = int(opt["--n"]), random.Random(int(opt["--seed"]))
    fails = {}
    def fail(kind, msg):
        fails.setdefault(kind, []).append(msg)

    def pv(m, t):
        try:
            out = m.parse_version(t)
            return tuple(out) if isinstance(out, (tuple, list)) else out
        except ValueError:
            return "ValueError"
        except Exception as e:
            return "OTHER %s" % type(e).__name__
    for k in range(n):
        t = rand_version_text(r) if k >= len(NON_STR) else NON_STR[k]
        try: rr = ref_parse_version(t)
        except ValueError: rr = "ValueError"
        ra, rb = pv(A, t), pv(B, t)
        if not (ra == rb == rr):
            fail("parse_version", "%r: A=%r B=%r ref=%r" % (t, ra, rb, rr))
    for _ in range(n):
        v, rg = small_v(r), rand_ranges(r)
        x = (A.in_ranges(v, rg), B.in_ranges(v, rg), ref_in_ranges(v, rg))
        if not (x[0] == x[1] == x[2]) or not all(isinstance(q, bool) for q in x[:2]):
            fail("in_ranges", "%r %r: A=%r B=%r ref=%r" % (v, rg, *x))
    for od in (0, 4, 179):
        for sev in range(0, 101):
            x = (A.fix_by(od, sev), B.fix_by(od, sev), ref_fix_by(od, sev))
            if not (x[0] == x[1] == x[2]):
                fail("fix_by", "opened=%d sev=%d: A=%r B=%r ref=%r" % (od, sev, *x))
    for _ in range(n):
        c, s = r.randrange(1, 6), r.randrange(0, 101)
        fb = r.randrange(0, 200); d = r.choice([fb - 1, fb, fb + 1, r.randrange(0, 200)])
        e = r.choice([None, d - 1, d, d + 1, 0])
        if d < 0 or (e is not None and e < 0): continue
        x = (A.weight(c, s, e, fb, d), B.weight(c, s, e, fb, d), ref_weight(c, s, e, fb, d))
        if not (x[0] == x[1] == x[2]):
            fail("weight", "crit=%d sev=%d expl=%r fix_by=%d d=%d: A=%r B=%r ref=%r" % (c, s, e, fb, d, *x))
    exact_b = opt["--plan-exact-b"] == "1"
    for _ in range(n):
        w = rand_world(r)
        assert consistent(w)
        ref = ref_make_plan(*copy.deepcopy(w))
        assert not check_rules(ref, *w), (check_rules(ref, *w), w)
        for nm, m, exact in (("A", A, True), ("B", B, exact_b)):
            p = call_plan(m.make_plan, w)
            vio = [p] if isinstance(p, str) else check_rules(p, *w)
            if vio and len(fails.get("rules_" + nm, [])) < 1:
                def f(x, m=m):
                    q = call_plan(m.make_plan, x)
                    return isinstance(q, str) or bool(check_rules(q, *x))
                s = shrink(w, f); q = call_plan(m.make_plan, s)
                fail("rules_" + nm, "world=%r\n   plan=%r\n   violations=%r" % (s, q, q if isinstance(q, str) else check_rules(q, *s)))
            elif vio:
                fail("rules_" + nm, "(more)")
            if exact and not vio and p != ref:
                if len(fails.get("policy14_" + nm, [])) < 1:
                    def g(x, m=m):
                        q = call_plan(m.make_plan, x)
                        return q != ref_make_plan(*copy.deepcopy(x))
                    s = shrink(w, g)
                    fail("policy14_" + nm, "world=%r\n   %s=%r\n   ref=%r" % (s, nm, call_plan(m.make_plan, s), ref_make_plan(*copy.deepcopy(s))))
                else:
                    fail("policy14_" + nm, "(more)")
            if not isinstance(p, str) and call_plan(m.make_plan, w) != p:
                fail("determinism_" + nm, "world=%r" % (w,))
    print("A=%s\nB=%s\ncases per group=%d seed=%s" % (a_path, b_path, n, opt["--seed"]))
    if not fails:
        print("PASS: A, B and the referee reference agree; all plans obey rules 3 and 4")
        return 0
    for k, v in sorted(fails.items()):
        print("FAIL %s: %d disagreement(s); smallest/first:" % (k, len(v)))
        for m in sorted(set(x for x in v if x != "(more)"), key=len)[:3]:
            print("   " + m)
    return 1

if __name__ == "__main__":
    sys.exit(main())
