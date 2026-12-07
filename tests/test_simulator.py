import pytest

from grpc_service import client
from grpc_service.backends import InMemoryInspectionSink, InMemoryProjectDirectory
from grpc_service.processor import InspectionProcessor
from grpc_service.server import create_server
from simulator import inspection_simulator as sim


@pytest.fixture
def target():
    processor = InspectionProcessor(InMemoryProjectDirectory(), InMemoryInspectionSink())
    server, port = create_server(processor, host="127.0.0.1", port=0)
    server.start()
    yield f"127.0.0.1:{port}"
    server.stop(grace=None)


def test_scenario_names_are_unique_and_cover_the_guide():
    names = [s.name for s in sim.build_scenarios()]
    assert len(names) == len(set(names))
    for required in (
        "normal", "outside_radius", "poor_gps_accuracy", "invalid_latitude",
        "progress_below_0", "progress_above_100", "unknown_project",
        "unknown_milestone", "repeated_submission", "service_unavailable",
    ):
        assert required in names


def test_all_scenarios_behave_as_expected(target):
    results = sim.run_scenarios(target)
    failures = [(s.name, problems) for s, ok, problems in results if not ok]
    assert failures == []


def test_unknown_scenario_name_is_reported(target):
    with pytest.raises(ValueError):
        sim.run_scenarios(target, ["does_not_exist"])


def test_a_wrong_expectation_is_detected(target):
    wrong = sim.Scenario(
        "wrong", "expects the wrong thing",
        [sim.Step(client.build_sample_inspection(), {"accepted": False})],
    )
    ok, problems = sim.run_scenario(target, wrong)
    assert not ok and "accepted=True" in problems[0]


def test_realistic_sequence_is_repeatable_and_ends_at_100():
    a = sim.realistic_sequence(10, seed=1)
    b = sim.realistic_sequence(10, seed=1)
    assert [m.latitude for m in a] == [m.latitude for m in b]
    assert [m.progress_percentage for m in a] == sorted(m.progress_percentage for m in a)
    assert a[-1].progress_percentage == 100


def test_realistic_sequence_is_accepted_by_the_server(target):
    for msg in sim.realistic_sequence(15):
        assert client.send_one(target, msg).accepted
