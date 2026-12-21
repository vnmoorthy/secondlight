"""In-memory state of the service and the operations that change it.

Every method runs under the server's single lock. Facts are recorded with the day they were
learned (changes history, closed exposures); current values are derived from them.
"""
import bisect

import domain


class Refusal(Exception):
    def __init__(self, status, code, message):
        Exception.__init__(self, message)
        self.status = status
        self.code = code
        self.message = message


def error_body(code, message):
    return {"error": {"code": code, "message": message}}


def team_caller(team_id):
    return "team:" + team_id


class State:
    def __init__(self):
        self.reset({"teams": [], "deployments": [], "feed_token": None,
                    "scanner_token": None, "ops_token": None})

    # ---- reset / transfer -------------------------------------------------
    def reset(self, body):
        self.teams = {t["team_id"]: {} for t in body["teams"]}
        self.token_to_caller = {}
        self.caller_to_token = {}
        self.used_tokens = set()
        for t in body["teams"]:
            self._give_token(team_caller(t["team_id"]), t["token"])
        for role in ("feed", "scanner", "ops"):
            tok = body.get(role + "_token")
            if tok is not None:
                self._give_token(role, tok)
        self.deployments = {}
        for d in body["deployments"]:
            self.deployments[d["deployment_id"]] = {
                "team_id": d["team_id"],
                "criticality": d["criticality"],
                "windows": list(d["windows"]),
                "packages": {},
                "last_scan_day": None,
                "changes": [],
            }
        self.releases = {}          # pkg -> sorted list of version tuples
        self.release_days = {}      # (pkg, version tuple) -> day
        self.advisories = {}        # adv_id -> record
        self.adv_by_pkg = {}        # pkg -> list of adv_id
        self.dep_by_pkg = {}        # pkg -> set of dep_id
        self.exposures = {}         # dep_id -> {adv_id: {"opened_day", "fix_by"}}
        self.closed_exposures = []  # facts: dep, adv, opened_day, fix_by, closed_day
        self.scans = []             # facts: dep, day, packages
        self.token_grants = []      # facts: caller, day
        self.plans = {}             # day -> plan body
        self.highest_day = 0
        self.idem = {}              # (caller, key) -> {"path", "body", "status", "resp"}

    def _give_token(self, caller, token):
        old = self.caller_to_token.get(caller)
        if old is not None:
            self.token_to_caller.pop(old, None)
        self.caller_to_token[caller] = token
        self.token_to_caller[token] = caller
        self.used_tokens.add(token)

    def to_doc(self):
        fmt = domain.format_version
        return {
            "teams": sorted(self.teams),
            "caller_to_token": self.caller_to_token,
            "used_tokens": sorted(self.used_tokens),
            "deployments": {
                k: {
                    "team_id": d["team_id"], "criticality": d["criticality"],
                    "windows": d["windows"],
                    "packages": {p: fmt(v) for p, v in d["packages"].items()},
                    "last_scan_day": d["last_scan_day"], "changes": d["changes"],
                } for k, d in self.deployments.items()
            },
            "releases": [[p, fmt(v), day] for (p, v), day in self.release_days.items()],
            "advisories": {k: self._advisory_json(k) for k in self.advisories},
            "exposures": [[dep, adv, e["opened_day"], e["fix_by"]]
                          for dep, m in self.exposures.items() for adv, e in m.items()],
            "closed_exposures": self.closed_exposures,
            "scans": self.scans,
            "token_grants": self.token_grants,
            "plans": [[day, p] for day, p in self.plans.items()],
            "highest_day": self.highest_day,
            "idem": [[c, k, r["path"], r["body"], r["status"], r["resp"]]
                     for (c, k), r in self.idem.items()],
        }

    @classmethod
    def from_doc(cls, doc):
        pv = domain.parse_version
        s = cls()
        s.teams = {t: {} for t in doc["teams"]}
        s.caller_to_token = dict(doc["caller_to_token"])
        s.token_to_caller = {t: c for c, t in s.caller_to_token.items()}
        s.used_tokens = set(doc["used_tokens"])
        for k, d in doc["deployments"].items():
            pk = {p: pv(v) for p, v in d["packages"].items()}
            s.deployments[k] = {
                "team_id": d["team_id"], "criticality": d["criticality"],
                "windows": list(d["windows"]), "packages": pk,
                "last_scan_day": d["last_scan_day"],
                "changes": [dict(c) for c in d["changes"]],
            }
            for p in pk:
                s.dep_by_pkg.setdefault(p, set()).add(k)
        for p, v, day in doc["releases"]:
            vt = pv(v)
            bisect.insort(s.releases.setdefault(p, []), vt)
            s.release_days[(p, vt)] = day
        for k, a in doc["advisories"].items():
            s._store_advisory(k, a["package"], a["ranges"], a["severity"], a["likelihood"],
                              a["published_day"], a["exploited_day"])
        for dep, adv, opened, fb in doc["exposures"]:
            s.exposures.setdefault(dep, {})[adv] = {"opened_day": opened, "fix_by": fb}
        s.closed_exposures = list(doc["closed_exposures"])
        s.scans = list(doc["scans"])
        s.token_grants = list(doc["token_grants"])
        s.plans = {day: p for day, p in doc["plans"]}
        s.highest_day = doc["highest_day"]
        s.idem = {(c, k): {"path": path, "body": body, "status": st, "resp": resp}
                  for c, k, path, body, st, resp in doc["idem"]}
        return s

    # ---- reads ------------------------------------------------------------
    def _values_on(self, dep, day):
        """Criticality and windows the deployment has on `day` (§8 changes)."""
        crit, windows = dep["criticality"], dep["windows"]
        # dep holds current values; walk changes back to find the ones in force on `day`.
        for ch in reversed(dep["changes"]):
            if ch["day"] <= day:
                break
            crit, windows = ch["before_criticality"], ch["before_windows"]
        return crit, windows

    def deployment_json(self, dep_id):
        d = self.deployments[dep_id]
        return {
            "deployment_id": dep_id, "team_id": d["team_id"],
            "criticality": d["criticality"], "windows": list(d["windows"]),
            "packages": [{"package": p, "version": domain.format_version(d["packages"][p])}
                         for p in sorted(d["packages"])],
            "last_scan_day": d["last_scan_day"],
        }

    def _advisory_json(self, adv_id):
        a = self.advisories[adv_id]
        return {
            "advisory_id": adv_id, "package": a["package"],
            "ranges": [dict(r) for r in a["ranges_json"]],
            "severity": a["severity"], "likelihood": a["likelihood"],
            "published_day": a["published_day"], "exploited_day": a["exploited_day"],
        }

    def advisory_json(self, adv_id):
        return self._advisory_json(adv_id)

    def exposure_json(self, dep_id, adv_id):
        e = self.exposures[dep_id][adv_id]
        a = self.advisories[adv_id]
        dep = self.deployments[dep_id]
        return {
            "deployment_id": dep_id, "advisory_id": adv_id, "package": a["package"],
            "version": domain.format_version(dep["packages"][a["package"]]),
            "opened_day": e["opened_day"], "fix_by": e["fix_by"],
            "exploited": a["exploited_day"] is not None,
            "overdue": self.highest_day > e["fix_by"],
        }

    def list_exposures(self, dep_ids, limit, after):
        out = []
        has_more = False
        for dep_id in sorted(dep_ids):
            if after is not None and dep_id < after[0]:
                continue
            m = self.exposures.get(dep_id)
            if not m:
                continue
            for adv_id in sorted(m):
                if after is not None and (dep_id, adv_id) <= after:
                    continue
                if len(out) >= limit:
                    has_more = True
                    break
                out.append(self.exposure_json(dep_id, adv_id))
            if has_more:
                break
        return {"exposures": out, "has_more": has_more}

    def summary(self):
        d = self.highest_day
        n = overdue = exploited = risk = 0
        for dep_id, m in self.exposures.items():
            crit, _ = self._values_on(self.deployments[dep_id], d)
            for adv_id, e in m.items():
                a = self.advisories[adv_id]
                n += 1
                if d > e["fix_by"]:
                    overdue += 1
                if a["exploited_day"] is not None:
                    exploited += 1
                risk += domain.weight(crit, a["severity"], a["exploited_day"], e["fix_by"], d)
        return {"day": d, "open_exposures": n, "overdue": overdue,
                "exploited_open": exploited, "risk": risk}

    # ---- state-step operations (after idempotency and stale_time) -----------
    def op_release(self, body):
        pkg, vt, day = body["package"], domain.parse_version(body["version"]), body["day"]
        if (pkg, vt) in self.release_days:
            raise Refusal(409, "already_released", "package and version already released")
        bisect.insort(self.releases.setdefault(pkg, []), vt)
        self.release_days[(pkg, vt)] = day
        return 201, {"release": {"package": pkg, "version": body["version"], "day": day}}

    def _store_advisory(self, adv_id, pkg, ranges_json, severity, likelihood, published, exploited):
        pv = domain.parse_version
        ranges = [(None if r["introduced"] is None else pv(r["introduced"]),
                   None if r["fixed"] is None else pv(r["fixed"])) for r in ranges_json]
        self.advisories[adv_id] = {
            "package": pkg, "ranges": ranges,
            "ranges_json": [{"introduced": r["introduced"], "fixed": r["fixed"]} for r in ranges_json],
            "severity": severity, "likelihood": likelihood,
            "published_day": published, "exploited_day": exploited,
        }
        self.adv_by_pkg.setdefault(pkg, []).append(adv_id)

    def op_advisory(self, body):
        adv_id, day = body["advisory_id"], body["day"]
        if adv_id in self.advisories:
            raise Refusal(409, "already_exists", "advisory already exists")
        self._store_advisory(adv_id, body["package"], body["ranges"], body["severity"],
                             body["likelihood"], day, None)
        a = self.advisories[adv_id]
        for dep_id in self.dep_by_pkg.get(a["package"], ()):
            v = self.deployments[dep_id]["packages"][a["package"]]
            if domain.in_ranges(v, a["ranges"]):
                self._open(dep_id, adv_id, day)
        return 201, {"advisory": self._advisory_json(adv_id)}

    def op_exploited(self, adv_id, body):
        a = self.advisories[adv_id]
        if a["exploited_day"] is not None:
            raise Refusal(409, "already_exploited", "advisory already flagged exploited")
        a["exploited_day"] = body["day"]
        return 200, {"advisory": self._advisory_json(adv_id)}

    def _open(self, dep_id, adv_id, day):
        sev = self.advisories[adv_id]["severity"]
        self.exposures.setdefault(dep_id, {})[adv_id] = {
            "opened_day": day, "fix_by": domain.fix_by(day, sev)}

    def _close(self, dep_id, adv_id, day):
        e = self.exposures[dep_id].pop(adv_id)
        if not self.exposures[dep_id]:
            del self.exposures[dep_id]
        self.closed_exposures.append([dep_id, adv_id, e["opened_day"], e["fix_by"], day])

    def op_scan(self, dep_id, body):
        day = body["day"]
        new = {}
        for item in body["packages"]:
            vt = domain.parse_version(item["version"])
            if (item["package"], vt) not in self.release_days:
                raise Refusal(409, "unknown_release",
                              "%s %s has not been released" % (item["package"], item["version"]))
            new[item["package"]] = vt
        dep = self.deployments[dep_id]
        old = dep["packages"]
        for pkg in set(old) | set(new):
            for adv_id in self.adv_by_pkg.get(pkg, ()):
                ranges = self.advisories[adv_id]["ranges"]
                before = pkg in old and domain.in_ranges(old[pkg], ranges)
                after = pkg in new and domain.in_ranges(new[pkg], ranges)
                if after and not before:
                    self._open(dep_id, adv_id, day)
                elif before and not after:
                    self._close(dep_id, adv_id, day)
                # both: same exposure stays open (ruling R1)
        for pkg in old:
            if pkg not in new:
                self.dep_by_pkg[pkg].discard(dep_id)
        for pkg in new:
            self.dep_by_pkg.setdefault(pkg, set()).add(dep_id)
        dep["packages"] = new
        dep["last_scan_day"] = day
        self.scans.append([dep_id, day, [[p, domain.format_version(v)] for p, v in sorted(new.items())]])
        return 200, {"deployment": self.deployment_json(dep_id)}

    def op_change(self, dep_id, body):
        dep = self.deployments[dep_id]
        dep["changes"].append({"day": body["day"],
                               "before_criticality": dep["criticality"],
                               "before_windows": list(dep["windows"]),
                               "criticality": body.get("criticality"),
                               "windows": body.get("windows")})
        if body.get("criticality") is not None:
            dep["criticality"] = body["criticality"]
        if body.get("windows") is not None:
            dep["windows"] = list(body["windows"])
        return 200, {"deployment": self.deployment_json(dep_id)}

    def op_tokens(self, body):
        if "team_id" in body and body["team_id"] is not None:
            if body["team_id"] not in self.teams:
                raise Refusal(404, "not_found", "unknown team")
            caller = team_caller(body["team_id"])
            answer = {"team_id": body["team_id"], "day": body["day"]}
        else:
            caller = body["role"]
            answer = {"role": body["role"], "day": body["day"]}
        if body["token"] in self.used_tokens:
            raise Refusal(409, "token_taken", "token is or was held by a caller")
        self._give_token(caller, body["token"])
        self.token_grants.append([caller, body["day"]])
        return 200, {"token": answer}

    def op_plan(self, body):
        day, slots = body["day"], body["slots"]
        if day in self.plans:
            raise Refusal(409, "already_planned", "a plan already exists for this day")
        deps = {}
        for dep_id, d in self.deployments.items():
            crit, windows = self._values_on(d, day)
            deps[dep_id] = {"criticality": crit, "windows": windows, "packages": d["packages"]}
        advs = {k: {"package": a["package"], "ranges": a["ranges"], "severity": a["severity"],
                    "exploited_day": a["exploited_day"]} for k, a in self.advisories.items()}
        exps = {(dep, adv): e for dep, m in self.exposures.items() for adv, e in m.items()}
        upgrades = domain.make_plan(day, slots, deps, self.releases, advs, exps)
        plan = {"day": day, "slots": slots, "upgrades": upgrades}
        self.plans[day] = plan
        return 201, {"plan": plan}
