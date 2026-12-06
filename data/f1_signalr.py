"""The live F1 timing feed: SignalR Core websocket client and recording format.

F1's static ``.jsonStream`` archive is only written after a session ends, so
the genuinely-live feed is the SignalR Core websocket at
``wss://livetiming.formula1.com/signalrcore``, the same stream the broadcast
graphics use. FastF1 ships a client for it but (a) defaults to requiring an
F1TV subscription token and (b) its ``no_auth=True`` path is broken in 3.8.3:
it passes ``access_token_factory=None`` where signalrcore requires a callable,
raising ``TypeError: access_token_factory is not function``. We subclass it to
connect with an empty-string token factory, which the core timing topics
(TimingData, DriverList, TimingAppData, WeatherData, ...) accept without auth.

Recordings are FastF1's ``SignalRClient`` output: one ``[topic, payload, ts]``
Python-repr record per line. ``live/sources.py`` owns connecting, recording
and the watchdog; ``live/recording.py`` loads recordings for replay.
"""

from __future__ import annotations

import ast
import json
import logging
import time as _time

import requests
from fastf1.livetiming.client import SignalRClient
from signalrcore.hub_connection_builder import HubConnectionBuilder

logger = logging.getLogger(__name__)

_CONNECT_TIMEOUT_S = 30


class FreeSignalRClient(SignalRClient):
    """FastF1's ``SignalRClient`` with the broken ``no_auth`` path fixed.

    signalrcore requires ``access_token_factory`` to be callable; FastF1 passes
    ``None`` when ``no_auth=True``, which raises ``TypeError`` before the socket
    even opens. We pass a lambda returning an empty string instead — the core
    timing topics stream without a valid F1TV token.
    """

    def _run(self):
        self._output_file = open(self.filename, self.filemode)

        # Pre-negotiate for the AWSALBCORS load-balancer cookie (same as FastF1).
        r = requests.options(self._negotiate_url, headers=self.headers)
        try:
            self.headers.update({"Cookie": f"AWSALBCORS={r.cookies['AWSALBCORS']}"})
        except KeyError:
            logger.warning("No AWSALBCORS cookie returned by negotiate")

        options = {
            "verify_ssl": True,
            "access_token_factory": lambda: "",
            "headers": self.headers,
        }
        self._connection = (
            HubConnectionBuilder()
            .with_url(self._connection_url, options=options)
            .configure_logging(logging.WARNING)
            .build()
        )
        self._connection.on_open(self._on_connect)
        self._connection.on_close(self._on_close)
        self._connection.on("feed", self._on_message)
        self._connection.start()

        # Bounded: an open that never completes used to spin here forever with
        # the thread alive, so nothing ever revived the recorder.
        deadline = _time.monotonic() + _CONNECT_TIMEOUT_S
        while not self._is_connected:
            if _time.monotonic() > deadline:
                raise TimeoutError(f"SignalR did not connect within {_CONNECT_TIMEOUT_S}s")
            _time.sleep(0.1)

        self._connection.send(
            "Subscribe", [self.topics], on_invocation=self._on_message
        )


def _parse_line(line: str):
    """Parse one recorded record into ``(topic, ts, data_dict)`` or ``None``.

    Two line shapes (both valid Python literals):
    - snapshot: ``['Topic', '<json string>', '']`` — payload is a JSON string
    - delta:    ``['Topic', {dict}, 'ISO-ts']``     — payload is already a dict
    """
    line = line.strip()
    if not line:
        return None
    try:
        rec = ast.literal_eval(line)
    except (ValueError, SyntaxError):
        return None  # partial last line while the recorder is mid-write
    if not isinstance(rec, list) or len(rec) < 3:
        return None
    topic, payload, ts = rec[0], rec[1], rec[2]
    if isinstance(payload, str):
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            return None
    elif isinstance(payload, dict):
        data = payload
    else:
        return None
    return topic, ts, data
