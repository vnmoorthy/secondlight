"""A lower-loss Stage 1 planning strategy."""


def in_ranges(version, ranges):
    # "A version v is inside it when introduced is null or v is at least
    # introduced, and fixed is null or v is older than fixed."
    return any(
        (introduced is None or version >= introduced)
        and (fixed is None or version < fixed)
        for introduced, fixed in ranges
    )


def weight(criticality, severity, exploited_day, fix_by_day, day):
    # "weight = criticality x severity x (10 if the advisory's exploited_day
    # <= d else 1) x (5 if d > fix_by else 1)"
    exploited_multiplier = 10 if exploited_day is not None and exploited_day <= day else 1
    overdue_multiplier = 5 if day > fix_by_day else 1
    return criticality * severity * exploited_multiplier * overdue_multiplier


def _format_version(version):
    return ".".join(str(part) for part in version)


def make_plan(day, slots, deployments, releases, advisories, exposures):
    # "A plan upgrades only deployments whose windows include the plan's day,
    # only packages the deployment runs, and only to a released version newer
    # than the one it runs. It makes at most slots upgrades and at most one
    # per deployment and package."
    candidates_by_pair = {}
    for (deployment_id, advisory_id), exposure in exposures.items():
        deployment = deployments[deployment_id]
        advisory = advisories[advisory_id]
        package = advisory["package"]
        current_version = deployment["packages"].get(package)
        if current_version is None or day % 7 not in deployment["windows"]:
            continue

        # "An upgrade closes an exposure when the advisory's ranges do not
        # contain the upgrade's version."
        package_weights = []
        for other_advisory_id, other_advisory in advisories.items():
            if other_advisory["package"] != package:
                continue
            other_exposure = exposures.get((deployment_id, other_advisory_id))
            if other_exposure is None:
                continue
            package_weights.append(
                (
                    other_advisory_id,
                    weight(
                        deployment["criticality"],
                        other_advisory["severity"],
                        other_advisory["exploited_day"],
                        other_exposure["fix_by"],
                        day,
                    ),
                )
            )

        # "A service that plans better than this policy ends the same quarter
        # with a lower one." Prefer the release that closes the greatest total
        # current weight across every open advisory for this package; on a tie,
        # prefer the oldest such release.
        best = None
        for target_version in releases[package]:
            if target_version <= current_version:
                continue
            closed = [
                not in_ranges(target_version, advisories[other_advisory_id]["ranges"])
                for other_advisory_id, _ in package_weights
            ]
            if not any(closed):
                continue
            gain = sum(
                exposure_weight
                for (_, exposure_weight), is_closed in zip(package_weights, closed)
                if is_closed
            )
            key = (gain, -target_version[0], -target_version[1], -target_version[2])
            if best is None or key > best[0]:
                best = (key, target_version)
        if best is None:
            continue

        target_version = best[1]
        gain = best[0][0]
        candidate = (
            -gain,
            deployment_id,
            package,
            target_version,
        )
        candidates_by_pair.setdefault((deployment_id, package), candidate)

    candidates = list(candidates_by_pair.values())

    # "A plan makes fewer than slots upgrades only when no further upgrade
    # allowed by 3 would close an open exposure." Every candidate here is a
    # deployment/package pair with at least one open advisory and at least one
    # newer release that closes one; taking them until the slot limit meets 4.
    candidates.sort(key=lambda candidate: (candidate[0], candidate[1], candidate[2]))
    upgrades = []
    for _, deployment_id, package, target_version in candidates[:slots]:
        upgrades.append(
            {
                "deployment_id": deployment_id,
                "package": package,
                "version": _format_version(target_version),
            }
        )
    return upgrades
