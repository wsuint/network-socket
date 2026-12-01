"""Wire protocol for the TCP interface mod (reference implementation).

Frame layout (exactly 64 bytes):
    UTF-8 plaintext || b'\\n' padding        = 64 bytes

The application plaintext is UTF-8 encoded and padded with b'\\n' to exactly 64
bytes. The receiver needs no plaintext length field: the first newline ends the
message and every byte after it must be newline padding. A plaintext that fills
all 64 bytes has no padding.

There is no encryption, authentication tag, request id, timestamp or replay
protection. Everything travels in plaintext.

Plaintext messages:
    type=request,name=<name>,power=<0-15>
    type=response,power=<0-15>,tick=<hold ticks>
    type=keepalive,name=<name>
    type=keepaliveok
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Optional

FRAME_SIZE: Final = 64
PLAINTEXT_SIZE: Final = FRAME_SIZE
PAD: Final = b"\n"
# The widest message is "type=request,name=<name>,power=15" (27 fixed bytes),
# so a 64-byte frame leaves 37 bytes for the name.
NAME_MAX_BYTES: Final = 37

_FORBIDDEN_NAME = {",", "=", "\n", "\r"}


class ProtocolError(ValueError):
    """Recoverable wire-format error; the caller drops the frame."""


@dataclass(frozen=True)
class Message:
    type: str
    name: Optional[str]
    power: int
    tick: int


def _validate_name(name: str) -> None:
    if not name:
        raise ProtocolError("name must not be empty")
    if len(name.encode("utf-8")) > NAME_MAX_BYTES:
        raise ProtocolError(f"name exceeds {NAME_MAX_BYTES} UTF-8 bytes")
    if any(ch in name for ch in _FORBIDDEN_NAME):
        raise ProtocolError("name contains a forbidden character")


def _parse_bounded_int(value: str, maximum: int, field: str) -> int:
    if not value or not value.isdigit() or len(value) > 10:
        raise ProtocolError(f"invalid {field}")
    parsed = int(value)
    if parsed < 0 or parsed > maximum:
        raise ProtocolError(f"invalid {field}")
    return parsed


def _field(part: str, expected_key: str) -> str:
    key, sep, value = part.partition("=")
    if not sep or key != expected_key:
        raise ProtocolError(f"expected field {expected_key}")
    return value


def parse_message(text: str) -> Message:
    """Strict parser: fixed field order and field count."""
    parts = text.split(",")
    if not parts:
        raise ProtocolError("empty message")
    message_type = _field(parts[0], "type")

    if message_type == "request":
        if len(parts) != 3:
            raise ProtocolError("wrong field count for request")
        name = _field(parts[1], "name")
        power = _parse_bounded_int(_field(parts[2], "power"), 15, "power")
        _validate_name(name)
        return Message("request", name, power, 0)

    if message_type == "response":
        if len(parts) != 3:
            raise ProtocolError("wrong field count for response")
        power = _parse_bounded_int(_field(parts[1], "power"), 15, "power")
        tick = _parse_bounded_int(_field(parts[2], "tick"), 2**31 - 1, "tick")
        return Message("response", None, power, tick)

    if message_type == "keepalive":
        if len(parts) != 2:
            raise ProtocolError("wrong field count for keepalive")
        name = _field(parts[1], "name")
        _validate_name(name)
        return Message("keepalive", name, 0, 0)

    if message_type == "keepaliveok":
        if len(parts) != 1:
            raise ProtocolError("wrong field count for keepaliveok")
        return Message("keepaliveok", None, 0, 0)

    raise ProtocolError(f"unknown message type {message_type!r}")


def build_request(name: str, power: int) -> str:
    text = f"type=request,name={name},power={power}"
    parse_message(text)
    return text


def build_response(power: int, tick: int) -> str:
    text = f"type=response,power={power},tick={tick}"
    parse_message(text)
    return text


def build_keepalive(name: str) -> str:
    text = f"type=keepalive,name={name}"
    parse_message(text)
    return text


def build_keepaliveok() -> str:
    text = "type=keepaliveok"
    parse_message(text)
    return text


def encode_frame(plaintext: str) -> bytes:
    raw = plaintext.encode("utf-8")
    if not raw:
        raise ProtocolError("plaintext is empty")
    if len(raw) > PLAINTEXT_SIZE:
        raise ProtocolError(
            f"plaintext is {len(raw)} bytes, exceeding the {PLAINTEXT_SIZE}-byte limit")
    return raw + PAD * (PLAINTEXT_SIZE - len(raw))


def decode_frame(frame: bytes) -> str:
    if len(frame) != FRAME_SIZE:
        raise ProtocolError(f"frame must be exactly {FRAME_SIZE} bytes")

    newline = frame.find(PAD)
    if newline < 0:
        newline = len(frame)
    if newline == 0:
        raise ProtocolError("plaintext is empty")
    if any(byte != PAD[0] for byte in frame[newline:]):
        raise ProtocolError("invalid plaintext padding")
    try:
        return frame[:newline].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProtocolError("plaintext is not UTF-8") from exc