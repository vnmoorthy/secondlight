"""Independent Stage 1 oracle for the Exposure domain rules."""

import re


_VERSION_PATTERN = re.compile(
    r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\Z"
)


def parse_version(text):
    # "A version is MAJOR.MINOR.PATCH: three non-negative integers of at most 9
    # digits each, separated by dots, with no leading zero (0 itself is allowed)
    # and nothing else."
    if not isinstance(text, str) or _VERSION_PATTERN.fullmatch(text) is None:
        raise ValueError("invalid version")
    return tuple(int(part) for part in text.split("."))


def in_ranges(version, ranges):
    # "A version v is inside it when introduced is null or v is at least
    # introduced, and fixed is null or v is older than fixed."
    return any(
        (introduced is None or version >= introduced)
        and (fixed is None or version < fixed)
        for introduced, fixed in ranges
    )


def fix_by(opened_day, severity):
    # "fix_by = opened_day + 7 for severity 90 or more, + 30 for 70 to 89,
    # + 90 for 40 to 69 and + 180 below 40."
    if severity >= 90:
        return opened_day + 7
    if severity >= 70:
        return opened_day + 30
    if severity >= 40:
        return opened_day + 90
    return opened_day + 180


def weight(criticality, severity, exploited_day, fix_by_day, day):
    # "weight = criticality x severity x (10 if the advisory's exploited_day
    # <= d else 1) x (5 if d > fix_by else 1)"
    exploited_multiplier = 10 if exploited_day is not None and exploited_day <= day else 1
    overdue_multiplier = 5 if day > fix_by_day else 1
    return criticality * severity * exploited_multiplier * overdue_multiplier


def _closing_release(package, current_version, releases, advisory):
    # "add one to the oldest released version newer than the one the deployment
    # runs that lies outside every range of that advisory."
    for released_version in releases[package]:
        if released_version > current_version and not in_ranges(
            released_version, advisory["ranges"]
        ):
            return released_version
    return None


def _format_version(version):
    return ".".join(str(part) for part in version)


def make_plan(day, slots, deployments, releases, advisories, exposures):
    # "For a plan, list each open exposure on a deployment whose windows include
    # the plan's day and which some released version newer than the one the
    # deployment runs would close. Rank them by weight on that day, highest
    # first; on a tie, the lower deployment_id, then the lower advisory_id."
    candidates = []
    for (deployment_id, advisory_id), exposure in exposures.items():
        deployment = deployments[deployment_id]
        advisory = advisories[advisory_id]
        package = advisory["package"]
        current_version = deployment["packages"].get(package)
        if current_version is None or day % 7 not in deployment["windows"]:
            continue
        target_version = _closing_release(
            package, current_version, releases, advisory
        )
        if target_version is None:
            continue
        exposure_weight = weight(
            deployment["criticality"],
            advisory["severity"],
            advisory["exploited_day"],
            exposure["fix_by"],
            day,
        )
        candidates.append(
            (
                -exposure_weight,
                deployment_id,
                advisory_id,
                package,
                target_version,
            )
        )

    candidates.sort(key=lambda candidate: candidate[:3])
    upgrades = []
    used_pairs = set()
    for _, deployment_id, _, package, target_version in candidates:
        pair = (deployment_id, package)
        if pair in used_pairs or len(upgrades) >= slots:
            continue
        upgrades.append(
            {
                "deployment_id": deployment_id,
                "package": package,
                "version": _format_version(target_version),
            }
        )
        used_pairs.add(pair)
        if len(upgrades) == slots:
            break
    return upgrades
