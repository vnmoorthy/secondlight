#!/usr/bin/env python3
"""Loss comparison of make_plan strategies on the same fresh random quarters (spec sections 10, 11, 14).
usage: loss_sim.py BASE_DOMAIN.py CANDIDATE.py [--seeds N] [--start S] [--days D]
Each day: feed events, teams' own deploys, plan, every upgrade carried out, then
loss += weights of the exposures that hold. Every plan is checked against rules 3 and 4.
"""
import copy, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import diff_domain as D

def quarter(seed, days):
    r = random.Random(seed)
    npk, ndep = r.randrange(5, 25), r.randrange(10, 60)
    pk = ["p%02d" % i for i in range(npk)]
    rel = {p: [(1, 0, 0)] for p in pk}
    deps = {"d%03d" % i: {"criticality": r.randrange(1, 6), "windows": sorted(r.sample(range(7), r.choice([1, 1, 2, 7]))),
                          "packages": {p: (1, 0, 0) for p in r.sample(pk, r.randrange(1, min(npk, 12) + 1))}} for i in range(ndep)}
    ev = []
    na = 0
    for d in range(days):
        e = {"rel": [], "adv": [], "expl": [], "own": [], "slots": r.choice([0, 1, 2, 3, 5, 8])}
        for p in pk:
            if r.random() < 0.08:
                v = rel[p][-1]; k = r.random()
                nv = (v[0], v[1], v[2] + 1) if k < 0.7 else (v[0], v[1] + 1, 0) if k < 0.93 else (v[0] + 1, 0, 0)
                rel[p].append(nv); e["rel"].append((p, nv))
        for _ in range(r.choice([0, 0, 1, 1, 2, 3])):
            p = r.choice(pk); vs = rel[p]; lo = r.choice([None] + vs); hi = r.choice([None] + vs[-3:] + [(vs[-1][0], vs[-1][1], vs[-1][2] + 1)])
            if lo is not None and hi is not None and not lo < hi: lo = None
            rg = [(lo, hi)]
            if r.random() < 0.2 and len(vs) > 2: rg.append((vs[-1], None))  # the newest release is affected too
            e["adv"].append(("A%04d" % na, {"package": p, "ranges": rg, "severity": r.choice([10, 35, 45, 60, 72, 80, 92, 99]), "exploited_day": None,
                                            "_expl": d + 1 + r.randrange(20) if r.random() < 0.15 else None})); na += 1
        if r.random() < 0.3:
            dd = r.choice(sorted(deps)); p = r.choice(pk); e["own"].append((dd, p, r.random()))
        ev.append(e)
    return deps, ev

def play(make_plan, seed, days):
    deps, ev = quarter(seed, days)
    rel, advs, exps, loss, viol, nup = {p: [(1, 0, 0)] for d in deps.values() for p in d["packages"]}, {}, {}, 0, [], 0
    bypkg = {}
    def sync(day):
        for k in [k for k in exps if not (advs[k[1]]["package"] in deps[k[0]]["packages"] and D.ref_in_ranges(deps[k[0]]["packages"][advs[k[1]]["package"]], advs[k[1]]["ranges"]))]:
            del exps[k]
        for d, dep in deps.items():
            for p, cur in dep["packages"].items():
                for a in bypkg.get(p, ()):
                    if (d, a) not in exps and D.ref_in_ranges(cur, advs[a]["ranges"]):
                        exps[(d, a)] = {"opened_day": day, "fix_by": D.ref_fix_by(day, advs[a]["severity"])}
    for day, e in enumerate(ev):
        for p, v in e["rel"]: rel.setdefault(p, [(1, 0, 0)]).append(v)
        for a, adv in e["adv"]:
            rel.setdefault(adv["package"], [(1, 0, 0)]); advs[a] = dict(adv); bypkg.setdefault(adv["package"], []).append(a)
        for a, adv in advs.items():
            if adv["_expl"] == day: adv["exploited_day"] = day
        for dd, p, x in e["own"]:
            vs = rel.setdefault(p, [(1, 0, 0)]); deps[dd]["packages"][p] = vs[int(x * len(vs))]
        sync(day)
        pub = {a: {k: v for k, v in adv.items() if k != "_expl"} for a, adv in advs.items()}
        args = [day, e["slots"], copy.deepcopy(deps), copy.deepcopy(rel), pub, copy.deepcopy(exps)]
        plan = make_plan(*copy.deepcopy(args))
        v = D.check_rules(plan, *args)
        if v: viol.append((seed, day, v[0])); plan = [u for u in plan if isinstance(u, dict)]
        for u in plan:
            try: deps[u["deployment_id"]]["packages"][u["package"]] = D.ref_parse_version(u["version"]); nup += 1
            except Exception: pass
        sync(day)
        loss += sum(D.ref_weight(deps[d]["criticality"], advs[a]["severity"], advs[a]["exploited_day"], x["fix_by"], day) for (d, a), x in exps.items())
    return loss, viol, nup

def main():
    a = sys.argv[1:]; opt = {"--seeds": 30, "--start": 1000, "--days": 90}
    pos = []; i = 0
    while i < len(a):
        if a[i] in opt: opt[a[i]] = int(a[i + 1]); i += 2
        else: pos.append(a[i]); i += 1
    base = D.load(pos[0], "base").make_plan; cand = D.load(pos[1], "cand").make_plan
    rows, allv = [], []
    for s in range(opt["--start"], opt["--start"] + opt["--seeds"]):
        lb, vb, _ = play(base, s, opt["--days"]); lc, vc, _ = play(cand, s, opt["--days"])
        allv += [("base",) + x for x in vb] + [("cand",) + x for x in vc]
        rows.append((s, lb, lc, (lc - lb) / lb * 100 if lb else 0.0))
    rows.sort(key=lambda x: x[3])
    for s, lb, lc, pct in rows: print("seed %d  base %10d  cand %10d  %+7.2f%%" % (s, lb, lc, pct))
    pcts = [x[3] for x in rows]; n = len(pcts)
    print("quarters %d  cand lower in %d, equal in %d, HIGHER in %d" % (n, sum(p < 0 for p in pcts), sum(p == 0 for p in pcts), sum(p > 0 for p in pcts)))
    print("change in loss: best %+.2f%%  median %+.2f%%  worst %+.2f%%  total %+.2f%%" % (pcts[0], pcts[n // 2], pcts[-1],
          (sum(x[2] for x in rows) - sum(x[1] for x in rows)) / max(1, sum(x[1] for x in rows)) * 100))
    print("rule violations: %d %s" % (len(allv), allv[:3]))
    return 1 if allv else 0
if __name__ == "__main__":
    sys.exit(main())
