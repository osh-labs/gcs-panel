"""MAVLink decoding. pymavlink is used as a parser only; nothing here can transmit."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from pymavlink.dialects.v20 import ardupilotmega

from gcspanel.mavlink.types import MavMessage, RadioStatusView

_MARKER_V2 = 0xFD
_NO_DBM = -128
_LINK_LOST = 1
_LINK_JAMMED = 2


class MavDecoder:
    """Turns received bytes into messages. A frame may be split across `feed` calls."""

    def __init__(self) -> None:
        self._parser = _new_parser()
        self._bad_bytes = 0

    @property
    def bad_bytes(self) -> int:
        """Bytes that were not part of a valid frame."""
        return self._bad_bytes

    def feed(self, data: bytes, *, t_mono: float, t_utc: float) -> list[MavMessage]:
        messages: list[MavMessage] = []
        try:
            # The first call takes the data; the next ones drain what the parser still holds.
            raw = self._parser.parse_char(data)
            while raw is not None:
                if isinstance(raw, ardupilotmega.MAVLink_bad_data):
                    self._bad_bytes += len(raw.data)
                else:
                    messages.append(_convert(raw, t_mono, t_utc))
                raw = self._parser.parse_char(b"")
            # The parser frees consumed bytes only when its buffer runs empty, which never happens
            # while every call ends in the middle of a frame.
            del self._parser.buf[: self._parser.buf_index]
            self._parser.buf_index = 0
        except Exception:  # input is untrusted, and a parser fault must not stop the panel
            self._bad_bytes += self._parser.buf_len()
            self._parser = _new_parser()
        return messages


def _new_parser() -> Any:
    parser = ardupilotmega.MAVLink(None)
    parser.robust_parsing = True
    return parser


def _convert(raw: Any, t_mono: float, t_utc: float) -> MavMessage:
    if isinstance(raw, ardupilotmega.MAVLink_unknown):
        # The parser leaves the header of a message outside the dialect empty. Such a frame still
        # uses a sequence number, so its source is read here. Its checksum cannot be verified.
        frame = bytes(raw.data)
        if frame[0] == _MARKER_V2:
            seq, sysid, compid = frame[4:7]
            msg_id = int.from_bytes(frame[7:10], "little")
        else:
            seq, sysid, compid, msg_id = frame[2:6]
    else:
        seq, sysid, compid = raw.get_seq(), raw.get_srcSystem(), raw.get_srcComponent()
        msg_id = raw.get_msgId()
    return MavMessage(
        t_mono=t_mono,
        t_utc=t_utc,
        sysid=sysid,
        compid=compid,
        seq=seq,
        msg_id=msg_id,
        name=raw.get_type(),
        fields={name: _json_safe(getattr(raw, name)) for name in raw.get_fieldnames()},
    )


def _json_safe(value: object) -> object:
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, bytes | bytearray):
        return value.hex()
    if isinstance(value, list | tuple):
        return tuple(_json_safe(item) for item in value)
    return value


def decode_radio_status(fields: Mapping[str, object], *, age_s: float) -> RadioStatusView:
    """Read a `RADIO_STATUS` injected by WFB-ng, which redefines the standard fields [SOURCE].

    `remnoise` holds flags, not a noise level, and `txbuf` has no meaning.
    """
    flags = _integer(fields, "remnoise") or 0
    return RadioStatusView(
        rssi_dbm=_dbm(fields, "rssi"),
        remrssi_dbm=_dbm(fields, "remrssi"),
        noise_dbm=_dbm(fields, "noise"),
        link_lost=bool(flags & _LINK_LOST),
        link_jammed=bool(flags & _LINK_JAMMED),
        rxerrors=_integer(fields, "rxerrors") or 0,
        fixed=_integer(fields, "fixed") or 0,
        age_s=age_s,
    )


def _integer(fields: Mapping[str, object], name: str) -> int | None:
    value = fields.get(name)
    return value if isinstance(value, int) else None


def _dbm(fields: Mapping[str, object], name: str) -> int | None:
    value = _integer(fields, name)
    if value is None:
        return None
    signed = value - 256 if value > 127 else value
    return None if signed == _NO_DBM else signed
