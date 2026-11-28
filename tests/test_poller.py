import datetime

import pytest
import requests
from pydexcom.errors import (
    AccountError,
    AccountErrorEnum,
    ArgumentError,
    ArgumentErrorEnum,
)

from dexterm.core import data, history, poller as poller_module
from dexterm.core.poller import FatalPollError, Poller
from dexterm.core.settings import Credentials, Metrics
from dexterm.core.state import read_watch_state

from .test_data import make_reading

T0 = datetime.datetime(2026, 1, 1, 10, 0, tzinfo=datetime.timezone.utc)


def minutes(value):
    return datetime.timedelta(minutes=value)


def reading_at(when, mg_dl=120):
    reading = make_reading()
    reading.datetime = when
    reading.mg_dl = mg_dl
    return reading


class StopLoop(Exception):
    pass


class FakeClock:
    def __init__(self, now):
        self.now = now
        self.waits = []

    def __call__(self):
        return self.now

    def advance(self, delta):
        self.now += delta


class FakeClient:
    """Returns (or raises) the scripted responses in order.

    A response is a list of readings, a single reading or an exception.
    """

    instances = 0

    def __init__(self, responses):
        self.responses = list(responses)
        self.requested_minutes = []

    def factory(self, credentials):
        FakeClient.instances += 1
        if self.responses and isinstance(self.responses[0], BaseException) and getattr(
            self.responses[0], "on_login", False
        ):
            raise self.responses.pop(0)
        return self

    def fetch_readings(self, minutes):
        self.requested_minutes.append(minutes)
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        if response is None:
            return []
        if not isinstance(response, list):
            return [response]
        return sorted(response, key=lambda reading: reading.datetime)


def make_poller(responses, now=T0 + minutes(2)):
    clock = FakeClock(now)
    client = FakeClient(responses)
    poller = Poller(
        Credentials(),
        Metrics(),
        client_factory=client.factory,
        clock=clock,
    )
    poller.fake_client = client
    return poller, clock


def test_new_reading_is_cached_and_next_poll_follows_the_sensor():
    poller, _ = make_poller([reading_at(T0)])

    delay = poller.poll_once()

    # Reading at 10:00, now 10:02: wait until 10:05:30
    assert delay == minutes(3) + datetime.timedelta(seconds=30)
    assert data.read_glucose_data()["Value"] == 120
    assert poller.state.last_error is None


def test_same_reading_is_not_rewritten_and_retried_soon(monkeypatch):
    poller, clock = make_poller([reading_at(T0), reading_at(T0)])
    poller.poll_once()

    writes = []
    monkeypatch.setattr(poller_module, "write_glucose_data", writes.append)
    clock.advance(minutes(4))  # 10:06, after the expected 10:05:30
    delay = poller.poll_once()

    assert writes == []
    assert delay == poller_module.RETRY_DELAY


def test_sensor_offline_polls_at_normal_pace():
    poller, clock = make_poller([reading_at(T0), reading_at(T0)])
    poller.poll_once()

    clock.advance(minutes(30))
    assert poller.poll_once() == poller_module.READING_INTERVAL


def test_newer_reading_replaces_the_cache():
    poller, clock = make_poller([reading_at(T0), reading_at(T0 + minutes(5), mg_dl=140)])
    poller.poll_once()
    clock.advance(minutes(4))

    poller.poll_once()

    assert data.read_glucose_data()["Value"] == 140


def test_network_errors_back_off_then_recover():
    errors = [requests.ConnectionError("offline") for _ in range(6)]
    poller, _ = make_poller(errors + [reading_at(T0)])

    delays = [poller.poll_once() for _ in range(6)]

    assert delays == [minutes(1), minutes(2), minutes(4), minutes(8), minutes(15), minutes(15)]
    assert poller.state.last_error == "offline"

    poller.poll_once()
    assert poller.state.last_error is None


def test_malformed_reading_is_retried():
    error = ArgumentError(ArgumentErrorEnum.GLUCOSE_READING_INVALID)
    poller, _ = make_poller([error])
    assert poller.poll_once() == minutes(1)


def test_no_reading_in_24_hours():
    poller, _ = make_poller([None])
    assert poller.poll_once() == poller_module.READING_INTERVAL


@pytest.mark.parametrize(
    "error",
    [
        AccountError(AccountErrorEnum.FAILED_AUTHENTICATION),
        ArgumentError(ArgumentErrorEnum.PASSWORD_INVALID),
        ValueError("Missing credentials: password"),
    ],
)
def test_configuration_errors_are_fatal(error):
    error.on_login = True
    poller, _ = make_poller([error])

    with pytest.raises(FatalPollError):
        poller.poll_once()
    assert poller.state.last_error == str(error)


def test_client_is_created_once():
    FakeClient.instances = 0
    poller, clock = make_poller([reading_at(T0), reading_at(T0 + minutes(5))])

    poller.poll_once()
    clock.advance(minutes(5))
    poller.poll_once()

    assert FakeClient.instances == 1


def test_run_writes_state_and_marks_it_stopped():
    poller, clock = make_poller([reading_at(T0), reading_at(T0)])
    seen_states = []

    def wait(seconds):
        seen_states.append(read_watch_state())
        clock.advance(datetime.timedelta(seconds=seconds))
        if len(seen_states) == 2:
            raise StopLoop

    poller._wait = wait
    with pytest.raises(StopLoop):
        poller.run()

    first = seen_states[0]
    assert first.running
    assert first.next_poll == T0 + minutes(5) + datetime.timedelta(seconds=30)

    final = read_watch_state()
    assert not final.running
    assert final.next_poll is None


def test_run_records_fatal_error_in_state():
    error = AccountError(AccountErrorEnum.FAILED_AUTHENTICATION)
    error.on_login = True
    poller, _ = make_poller([error])

    with pytest.raises(FatalPollError):
        poller.run()

    state = read_watch_state()
    assert not state.running
    assert state.last_error == "Failed to authenticate"


def stored_times():
    with history.open_history() as db:
        readings = history.get_readings(db, T0 - minutes(60 * 48), T0 + minutes(60 * 48))
    return [reading.timestamp for reading in readings]


def test_first_poll_asks_for_24_hours_and_stores_everything():
    backlog = [reading_at(T0 - minutes(5 * i)) for i in range(3)]
    poller, _ = make_poller([backlog])

    poller.poll_once()

    assert poller.fake_client.requested_minutes == [1440]
    assert stored_times() == [T0 - minutes(10), T0 - minutes(5), T0]
    assert data.read_glucose_data()["DT"] == T0.isoformat()


def test_next_polls_only_ask_since_the_last_reading():
    poller, clock = make_poller([reading_at(T0), reading_at(T0 + minutes(5))])
    poller.poll_once()  # 10:02
    clock.advance(minutes(4))  # 10:06

    poller.poll_once()

    assert poller.fake_client.requested_minutes == [1440, 7]


def test_missed_readings_are_recovered_after_an_outage():
    missed = [reading_at(T0 + minutes(5 * i)) for i in range(1, 7)]
    poller, clock = make_poller(
        [reading_at(T0), requests.ConnectionError("offline"), missed]
    )
    poller.poll_once()
    clock.advance(minutes(4))
    poller.poll_once()  # fails
    clock.advance(minutes(26))  # 10:32

    poller.poll_once()

    assert poller.fake_client.requested_minutes[-1] == 33
    assert len(stored_times()) == 7
    assert data.read_glucose_data()["DT"] == (T0 + minutes(30)).isoformat()


def test_restart_resumes_from_the_history():
    first, _ = make_poller([reading_at(T0)])
    first.poll_once()

    second, _ = make_poller([reading_at(T0)], now=T0 + minutes(62))
    second.poll_once()

    assert second.fake_client.requested_minutes == [63]


def test_restart_rewrites_a_missing_cache():
    first, _ = make_poller([reading_at(T0)])
    first.poll_once()
    data.GLUCOSE_FILE_PATH.unlink()

    second, _ = make_poller([reading_at(T0)], now=T0 + minutes(3))
    second.poll_once()

    assert data.read_glucose_data()["DT"] == T0.isoformat()


def make_alarm_poller(responses, now=T0 + minutes(2), **alarm_settings):
    from dexterm.core.settings import Alarms

    clock = FakeClock(now)
    client = FakeClient(responses)
    sent = []
    poller = Poller(
        Credentials(),
        Metrics(),
        client_factory=client.factory,
        clock=clock,
        alarms=Alarms(**alarm_settings),
        notifier=sent.extend,
    )
    return poller, clock, sent


def test_poller_sends_alarms():
    poller, clock, sent = make_alarm_poller([reading_at(T0, mg_dl=60), reading_at(T0 + minutes(5), mg_dl=120)])

    poller.poll_once()
    assert [(n.kind.value, n.event.value) for n in sent] == [("low", "alarm")]
    assert poller.state.active_alarms == ["low"]

    clock.advance(minutes(4))
    poller.poll_once()
    assert [(n.kind.value, n.event.value) for n in sent][-1] == ("low", "recovered")
    assert poller.state.active_alarms == []


def test_backoff_does_not_delay_the_missing_data_alarm():
    errors = [requests.ConnectionError("offline") for _ in range(6)]
    poller, clock, sent = make_alarm_poller([reading_at(T0)] + errors)
    poller.poll_once()  # reading at 10:00, polled at 10:02

    delays = []
    for _ in range(6):
        clock.advance(delays[-1] if delays else minutes(4))
        delays.append(poller.poll_once())

    # Without alarms the backoff would reach 15 min; the alarm is due at 10:20
    assert clock.now <= T0 + minutes(21)
    assert any(n.kind.value == "stale" for n in sent)
    assert sent[-1].detail == "offline"
