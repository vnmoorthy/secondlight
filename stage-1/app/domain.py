"""Pure decision logic for Exposure stage 1: versions, ranges, fix-by, weight, plans.

No storage, no network. Plain functions over plain data.
"""
import bisect
import re

_VERSION_RE = re.compile(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})", re.ASCII)


def parse_version(text):
    """§3: MAJOR.MINOR.PATCH, at most 9 digits each, no leading zero, nothing else."""
    if not isinstance(text, str):
        raise ValueError("version must be a string")
    m = _VERSION_RE.fullmatch(text)
    if not m:
        raise ValueError("not a version: %r" % (text,))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def format_version(v):
    return "%d.%d.%d" % v


def in_range(v, rng):
    introduced, fixed = rng
    return (introduced is None or v >= introduced) and (fixed is None or v < fixed)


def in_ranges(v, ranges):
    """§3/§1 rule 2: v is inside one of the ranges."""
    for rng in ranges:
        if in_range(v, rng):
            return True
    return False


def fix_by(opened_day, severity):
    """§9."""
    if severity >= 90:
        return opened_day + 7
    if severity >= 70:
        return opened_day + 30
    if severity >= 40:
        return opened_day + 90
    return opened_day + 180


def weight(criticality, severity, exploited_day, fix_by, d):
    """§11 weight of an open exposure on day d."""
    w = criticality * severity
    if exploited_day is not None and exploited_day <= d:
        w *= 10
    if d > fix_by:
        w *= 5
    return w


def in_windows(day, windows):
    """§3: d is in the windows when d mod 7 is one of them."""
    return (day % 7) in windows


def closing_version(current, released, ranges):
    """Oldest released version newer than `current` outside every range, or None."""
    start = bisect.bisect_right(released, current)
    for i in range(start, len(released)):
        if not in_ranges(released[i], ranges):
            return released[i]
    return None


def make_plan(day, slots, deployments, releases, advisories, exposures):
    """§14 starting policy, which obeys rules 3 and 4 of §1.

    Returns upgrades in selection order as dicts with a string version.
    """
    if slots <= 0:
        return []
    cache = {}
    candidates = []
    for (dep_id, adv_id), exp in exposures.items():
        dep = deployments[dep_id]
        if not in_windows(day, dep["windows"]):
            continue
        adv = advisories[adv_id]
        pkg = adv["package"]
        current = dep["packages"].get(pkg)
        if current is None:
            continue
        released = releases.get(pkg)
        if not released:
            continue
        key = (adv_id, current)
        if key in cache:
            target = cache[key]
        else:
            target = closing_version(current, released, adv["ranges"])
            cache[key] = target
        if target is None:
            continue
        w = weight(dep["criticality"], adv["severity"], adv["exploited_day"], exp["fix_by"], day)
        candidates.append((-w, dep_id, adv_id, pkg, target))
    candidates.sort()
    plan = []
    taken = set()
    for _negw, dep_id, _adv_id, pkg, target in candidates:
        if len(plan) >= slots:
            break
        if (dep_id, pkg) in taken:
            continue
        taken.add((dep_id, pkg))
        plan.append({"deployment_id": dep_id, "package": pkg, "version": format_version(target)})
    return plan
