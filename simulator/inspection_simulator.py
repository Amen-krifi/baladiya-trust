"""Inspection simulator: a fake field inspector that exercises the whole pathway.

Run from the repository root (the gRPC server must be running):
  python -m simulator.inspection_simulator --list
  python -m simulator.inspection_simulator                      all edge-case scenarios
  python -m simulator.inspection_simulator --scenarios outside_radius repeated_submission
  python -m simulator.inspection_simulator --realistic 20 --delay 0.5
  Against the real backend (worksite coordinates are mandatory there, so that case cannot exist):
  python -m simulator.inspection_simulator --exclude unconfigured_project

Every scenario states what the server SHOULD answer, so a run ends with a
PASS/FAIL table and a non-zero exit code if anything behaves differently.
"""

import argparse
import math
import random
import socket
import sys
import time
import uuid
from dataclasses import dataclass, field

from grpc_service import client
from grpc_service.backends import (
    SAMPLE_SITE_LAT,
    SAMPLE_SITE_LON,
    SAMPLE_UNCONFIGURED_PROJECT_ID,
)
from grpc_service.generated import telemetry_pb2 as pb

M_PER_DEG_LAT = 111_195.0  # metres in one degree of latitude


@dataclass
class Step:
    msg: object
    expect: dict  # keys: accepted, geo_status, error_code, created


@dataclass
class Scenario:
    name: str
    description: str
    steps: list = field(default_factory=list)
    unreachable: bool = False  # special case: talk to a server that is not there


def _ok(**extra):
    return {"accepted": True, **extra}


def _rejected(code, **extra):
    return {"accepted": False, "error_code": code, **extra}


def build_scenarios():
    """Fresh scenarios (fresh event IDs) every time this is called."""
    new = client.build_sample_inspection
    north = lambda metres: metres / M_PER_DEG_LAT
    duplicate = new()
    return [
        Scenario("normal", "typical inspection ~72 m from the site",
                 [Step(new(), _ok(geo_status="GEO_VERIFIED", created=True))]),
        Scenario("at_site", "inspector exactly at the worksite",
                 [Step(new(latitude=SAMPLE_SITE_LAT, longitude=SAMPLE_SITE_LON),
                       _ok(geo_status="GEO_VERIFIED"))]),
        Scenario("outside_radius", "~1.1 km away: stored but flagged for human review",
                 [Step(new(latitude=SAMPLE_SITE_LAT + north(1100)),
                       _ok(geo_status="GEO_OUTSIDE_RADIUS"))]),
        Scenario("near_boundary", "~495 m away with a 500 m radius: too close to call",
                 [Step(new(latitude=SAMPLE_SITE_LAT + north(495)),
                       _ok(geo_status="GEO_UNCERTAIN"))]),
        Scenario("poor_gps_accuracy", "GPS accuracy of 250 m: cannot decide",
                 [Step(new(gps_accuracy_m=250.0), _ok(geo_status="GEO_UNCERTAIN"))]),
        Scenario("invalid_latitude", "latitude 400 is impossible",
                 [Step(new(latitude=400.0),
                       _rejected("INVALID_COORDINATES", geo_status="GEO_INVALID"))]),
        Scenario("invalid_longitude", "longitude -200 is impossible",
                 [Step(new(longitude=-200.0), _rejected("INVALID_COORDINATES"))]),
        Scenario("progress_below_0", "progress -5 %",
                 [Step(new(progress_percentage=-5), _rejected("INVALID_PROGRESS"))]),
        Scenario("progress_above_100", "progress 150 %",
                 [Step(new(progress_percentage=150), _rejected("INVALID_PROGRESS"))]),
        Scenario("unknown_project", "well-formed project ID that does not exist",
                 [Step(new(project_id=str(uuid.uuid4())), _rejected("UNKNOWN_PROJECT"))]),
        Scenario("missing_project", "project ID left empty",
                 [Step(new(project_id=""), _rejected("INVALID_PROJECT_ID"))]),
        Scenario("unknown_milestone", "milestone that is not part of the project",
                 [Step(new(milestone_id=str(uuid.uuid4())), _rejected("UNKNOWN_MILESTONE"))]),
        Scenario("missing_milestone", "milestone ID left empty",
                 [Step(new(milestone_id=""), _rejected("INVALID_MILESTONE_ID"))]),
        Scenario("unconfigured_project", "project exists but has no worksite configured",
                 [Step(new(project_id=SAMPLE_UNCONFIGURED_PROJECT_ID),
                       _rejected("PROJECT_NOT_CONFIGURED"))]),
        Scenario("future_timestamp", "inspection dated one hour in the future",
                 [Step(new(captured_at_unix=int(time.time()) + 3600),
                       _rejected("INVALID_TIMESTAMP"))]),
        Scenario("repeated_submission", "same event sent twice: stored only once",
                 [Step(duplicate, _ok(created=True)),
                  Step(duplicate, _ok(created=False))]),
        Scenario("service_unavailable", "server is down: client must say so clearly",
                 unreachable=True),
    ]


def realistic_sequence(n, seed=42):
    """n inspections with growing progress; ~10% are far from the site."""
    rng = random.Random(seed)
    cos_lat = math.cos(math.radians(SAMPLE_SITE_LAT))
    now = int(time.time())
    messages = []
    for i in range(n):
        if rng.random() < 0.10:
            dist = rng.uniform(800, 1500)
        else:
            dist = abs(rng.gauss(0, 60))
        bearing = rng.uniform(0, 2 * math.pi)
        messages.append(
            client.build_sample_inspection(
                latitude=SAMPLE_SITE_LAT + dist * math.cos(bearing) / M_PER_DEG_LAT,
                longitude=SAMPLE_SITE_LON + dist * math.sin(bearing) / (M_PER_DEG_LAT * cos_lat),
                gps_accuracy_m=round(rng.uniform(5, 30), 1),
                progress_percentage=round(100 * (i + 1) / n),
                captured_at_unix=now - (n - i),
            )
        )
    return messages


def _check(response, expect):
    """Return a list of human-readable differences (empty = as expected)."""
    problems = []
    if "accepted" in expect and response.accepted != expect["accepted"]:
        problems.append(f"accepted={response.accepted}, expected {expect['accepted']}")
    if "geo_status" in expect:
        actual = pb.GeoStatus.Name(response.geo_status)
        if actual != expect["geo_status"]:
            problems.append(f"geo_status={actual}, expected {expect['geo_status']}")
    if "error_code" in expect and response.error_code != expect["error_code"]:
        problems.append(f"error_code={response.error_code!r}, expected {expect['error_code']!r}")
    if "created" in expect and response.created != expect["created"]:
        problems.append(f"created={response.created}, expected {expect['created']}")
    return problems


def _free_dead_target():
    with socket.socket() as s:  # a port nobody is listening on
        s.bind(("127.0.0.1", 0))
        return f"127.0.0.1:{s.getsockname()[1]}"


def run_scenario(target, scenario, connect_timeout=3.0):
    """Run one scenario. Returns (ok, list_of_problem_strings)."""
    if scenario.unreachable:
        try:
            client.send_one(
                _free_dead_target(), client.build_sample_inspection(), connect_timeout=1.0
            )
        except client.ServerUnreachable as exc:
            if "Cannot reach" in str(exc):
                return True, []
            return False, [f"unclear error message: {exc}"]
        return False, ["expected the server to be unreachable"]

    problems = []
    for number, step in enumerate(scenario.steps, start=1):
        response = client.send_one(target, step.msg, connect_timeout=connect_timeout)
        problems += [f"step {number}: {p}" for p in _check(response, step.expect)]
    return not problems, problems


def run_scenarios(target, names=None, exclude=None):
    """Run the chosen scenarios (all by default). Returns a list of results."""
    scenarios = build_scenarios()
    known = {s.name for s in scenarios}
    unknown = [n for n in (names or []) + (exclude or []) if n not in known]
    if unknown:
        raise ValueError("Unknown scenario(s): " + ", ".join(unknown))
    if names:
        scenarios = [s for s in scenarios if s.name in names]
    if exclude:
        scenarios = [s for s in scenarios if s.name not in exclude]
    results = []
    for scenario in scenarios:
        ok, problems = run_scenario(target, scenario)
        results.append((scenario, ok, problems))
    return results


def run_realistic(target, n, delay):
    counts = {}
    for i, msg in enumerate(realistic_sequence(n), start=1):
        r = client.send_one(target, msg)
        status = pb.GeoStatus.Name(r.geo_status)
        counts[status] = counts.get(status, 0) + 1
        print(
            f"#{i:<3} progress={msg.progress_percentage:>3}%  {status:<20} "
            f"{r.distance_to_site_m:7.1f} m  accepted={r.accepted}"
        )
        if delay and i < n:
            time.sleep(delay)
    print("Summary:", ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Fake field inspector.")
    parser.add_argument("--list", action="store_true", help="list scenarios and exit")
    parser.add_argument("--scenarios", nargs="+", metavar="NAME", help="run only these")
    parser.add_argument("--exclude", nargs="+", metavar="NAME", help="skip these scenarios")
    parser.add_argument("--realistic", type=int, metavar="N", help="send N realistic inspections")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds between realistic sends")
    args = parser.parse_args(argv)

    if args.list:
        for s in build_scenarios():
            print(f"{s.name:<22} {s.description}")
        return 0

    target = client.default_target()
    try:
        if args.realistic:
            run_realistic(target, args.realistic, args.delay)
            return 0
        results = run_scenarios(target, args.scenarios, args.exclude)
    except client.ServerUnreachable as exc:
        print(exc, file=sys.stderr)
        return 2
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2

    for scenario, ok, problems in results:
        print(f"{'PASS' if ok else 'FAIL'}  {scenario.name:<22} {scenario.description}")
        for p in problems:
            print(f"        - {p}")
    failed = sum(1 for _, ok, _ in results if not ok)
    print(f"\n{len(results) - failed}/{len(results)} scenarios behaved as expected.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
