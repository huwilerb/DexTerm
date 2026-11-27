"""Keep the glucose cache up to date by polling the Dexcom API.

The sensor sends a reading every 5 minutes, so instead of polling at a fixed
interval the poller waits until shortly after the next reading is expected.
"""

import datetime
import logging
import os
import time
from typing import Callable, Optional

import requests
from pydexcom import GlucoseReading
from pydexcom.errors import (
    AccountError,
    ArgumentError,
    ArgumentErrorEnum,
    DexcomError,
)

from dexterm.core.config import CLIENT_UPDATE_INTERVAL_MINUTES
from dexterm.core.data import format_reading, transform_reading_data, write_glucose_data
from dexterm.core.dexcom_client import DexcomClient
from dexterm.core.settings import Credentials, Metrics
from dexterm.core.state import WatchState, write_watch_state

logger = logging.getLogger(__name__)

READING_INTERVAL = datetime.timedelta(minutes=CLIENT_UPDATE_INTERVAL_MINUTES)
# Margin after the expected reading time, so Dexcom has received it
POLL_OFFSET = datetime.timedelta(seconds=30)
# Delay before asking again when the expected reading is not there yet
RETRY_DELAY = datetime.timedelta(minutes=1)
# Past this lateness the sensor is probably offline: poll at the normal pace
LATE_THRESHOLD = datetime.timedelta(minutes=10)
MAX_BACKOFF = datetime.timedelta(minutes=15)


class FatalPollError(Exception):
    """Configuration or authentication error: retrying would not help.

    Retrying on wrong credentials could even get the Dexcom account locked.
    """


def _is_transient(error: Exception) -> bool:
    """A malformed API response is worth retrying, unlike bad arguments."""
    return (
        isinstance(error, ArgumentError)
        and error.enum is ArgumentErrorEnum.GLUCOSE_READING_INVALID
    )


def _now() -> datetime.datetime:
    return datetime.datetime.now().astimezone()


class Poller:
    def __init__(
        self,
        credentials: Credentials,
        metrics: Metrics,
        *,
        client_factory: Callable[[Credentials], DexcomClient] = DexcomClient,
        clock: Callable[[], datetime.datetime] = _now,
        wait: Callable[[float], None] = time.sleep,
    ) -> None:
        self._credentials = credentials
        self._metrics = metrics
        self._client_factory = client_factory
        self._clock = clock
        self._wait = wait

        self._client: Optional[DexcomClient] = None
        self._last_reading_time: Optional[datetime.datetime] = None
        self._failures = 0
        self.state = WatchState(pid=os.getpid(), started_at=clock())

    def poll_once(self) -> datetime.timedelta:
        """Fetch the latest reading once and return how long to wait."""
        now = self._clock()
        self.state.last_poll = now

        try:
            if self._client is None:
                # Creating the client logs in; it is then reused, and pydexcom
                # renews the session by itself when it expires.
                self._client = self._client_factory(self._credentials)
            reading = self._client.fetch_latest_glucose()
        except (AccountError, ArgumentError, ValueError) as error:
            if _is_transient(error):
                return self._backoff(error)
            self.state.last_error = str(error)
            raise FatalPollError(str(error)) from error
        except (requests.RequestException, DexcomError) as error:
            return self._backoff(error)

        self._failures = 0
        self.state.last_success = now
        self.state.last_error = None

        if reading is None:
            logger.info("No reading in the last 24 hours")
            return READING_INTERVAL

        if self._last_reading_time is None or reading.datetime > self._last_reading_time:
            self._store(reading)

        return self._delay_until_next_reading(now)

    def _backoff(self, error: Exception) -> datetime.timedelta:
        self._failures += 1
        delay = min(RETRY_DELAY * 2 ** (self._failures - 1), MAX_BACKOFF)
        self.state.last_error = str(error) or type(error).__name__
        logger.warning("Fetch failed (%s), retrying in %s", self.state.last_error, delay)
        return delay

    def _store(self, reading: GlucoseReading) -> None:
        data = transform_reading_data(self._metrics, reading)
        write_glucose_data(data)
        self._last_reading_time = reading.datetime
        logger.info(
            "New reading: %s (measured at %s)",
            format_reading(data),
            reading.datetime.astimezone().strftime("%H:%M"),
        )

    def _delay_until_next_reading(self, now: datetime.datetime) -> datetime.timedelta:
        assert self._last_reading_time is not None
        expected = self._last_reading_time + READING_INTERVAL + POLL_OFFSET
        delay = expected - now
        if delay > datetime.timedelta(0):
            return min(delay, READING_INTERVAL + POLL_OFFSET)
        if now - expected < LATE_THRESHOLD:
            return RETRY_DELAY
        return READING_INTERVAL

    def run(self) -> None:
        """Poll until interrupted (KeyboardInterrupt) or a fatal error."""
        logger.info("Watching glucose readings (pid %s)", self.state.pid)
        try:
            while True:
                delay = self.poll_once()
                self.state.next_poll = self._clock() + delay
                write_watch_state(self.state)
                self._wait(delay.total_seconds())
        finally:
            self.state.running = False
            self.state.next_poll = None
            write_watch_state(self.state)
