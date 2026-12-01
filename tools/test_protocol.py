#!/usr/bin/env python3
"""Tests for the Python reference protocol/server, including sticky/split frames."""
from __future__ import annotations

import contextlib
import io
import socket
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tcp_protocol as proto  # noqa: E402
from tcp_test_server import (  # noqa: E402
    BusinessContext,
    ClientConnection,
    TcpTestServer,
    serve,
)


class TestClient:
    def __init__(self, host: str, port: int, name: str = "test") -> None:
        self.name = name
        self.sock = socket.create_connection((host, port), timeout=2.0)
        self.sock.settimeout(2.0)
        self._buffer = bytearray()

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass

    def send_text(self, text: str, split: bool = False) -> None:
        frame = proto.encode_frame(text)
        if split:
            self.sock.sendall(frame[:32])
            time.sleep(0.01)
            self.sock.sendall(frame[32:])
        else:
            self.sock.sendall(frame)

    def send_request(self, power: int, split: bool = False) -> None:
        self.send_text(proto.build_request(self.name, power), split)

    def send_keepalive(self, split: bool = False) -> None:
        self.send_text(proto.build_keepalive(self.name), split)

    def read_frame(self, timeout: float | None = None) -> bytes | None:
        old_timeout = self.sock.gettimeout()
        if timeout is not None:
            self.sock.settimeout(timeout)
        try:
            while len(self._buffer) < proto.FRAME_SIZE:
                chunk = self.sock.recv(4096)
                if not chunk:
                    raise EOFError("connection closed")
                self._buffer.extend(chunk)
            frame = bytes(self._buffer[:proto.FRAME_SIZE])
            del self._buffer[:proto.FRAME_SIZE]
            return frame
        except socket.timeout:
            return None
        finally:
            if timeout is not None:
                self.sock.settimeout(old_timeout)

    def read_message(self, timeout: float | None = None) -> proto.Message | None:
        frame = self.read_frame(timeout)
        if frame is None:
            return None
        return proto.parse_message(proto.decode_frame(frame))

    def wait_eof(self, timeout: float = 2.0) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                chunk = self.sock.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                return True
            if chunk == b"":
                return True
        return False


class ProtocolUnitTests(unittest.TestCase):
    def test_frame_roundtrip_and_padding(self) -> None:
        text = "type=response,power=9,tick=2"
        frame = proto.encode_frame(text)
        self.assertEqual(len(frame), 64)
        self.assertEqual(frame[len(text):], b"\n" * (64 - len(text)))
        self.assertEqual(proto.decode_frame(frame), text)

    def test_frame_max_plaintext_roundtrip(self) -> None:
        text = "x" * proto.PLAINTEXT_SIZE
        frame = proto.encode_frame(text)
        self.assertEqual(len(frame), 64)
        self.assertEqual(frame, text.encode("utf-8"))
        self.assertEqual(proto.decode_frame(frame), text)

    def test_frame_too_large_is_blocked(self) -> None:
        with self.assertRaises(proto.ProtocolError):
            proto.encode_frame("x" * (proto.PLAINTEXT_SIZE + 1))

    def test_empty_plaintext_is_blocked(self) -> None:
        with self.assertRaises(proto.ProtocolError):
            proto.encode_frame("")
        with self.assertRaises(proto.ProtocolError):
            proto.decode_frame(b"\n" * 64)

    def test_name_utf8_byte_limit(self) -> None:
        exactly_37 = "a" * 37
        text = proto.build_request(exactly_37, 15)
        self.assertEqual(len(text.encode("utf-8")), 64)
        self.assertEqual(len(proto.encode_frame(text)), 64)
        self.assertEqual(len(proto.encode_frame(proto.build_keepalive(exactly_37))), 64)
        # 13 Chinese characters are 39 UTF-8 bytes, over the 37-byte limit.
        too_long = "中" * 13
        with self.assertRaises(proto.ProtocolError):
            proto.build_keepalive(too_long)

    def test_invalid_padding_fails(self) -> None:
        frame = b"a\nb" + b"\n" * 61
        with self.assertRaises(proto.ProtocolError):
            proto.decode_frame(frame)

    def test_parse_request_and_order(self) -> None:
        text = "type=request,name=n,power=15"
        message = proto.parse_message(text)
        self.assertEqual((message.type, message.name, message.power),
                         ("request", "n", 15))
        with self.assertRaises(proto.ProtocolError):
            proto.parse_message("type=request,power=15,name=n")
        with self.assertRaises(proto.ProtocolError):
            proto.parse_message("type=response,power=16,tick=2")
        with self.assertRaises(proto.ProtocolError):
            proto.parse_message("type=request,name=a=b,power=1")
        with self.assertRaises(proto.ProtocolError):
            proto.parse_message("type=keepaliveok,extra=1")


class ServerIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # Protocol tests must be deterministic even if the user is editing
        # ClientConnection.handle_request() for their own business.
        cls._original_business = ClientConnection.handle_request
        ClientConnection.handle_request = (
            lambda connection, message: (message.power, connection.server.default_tick)
        )
        cls.server = TcpTestServer(port=0, keepalive=5,
                                   default_tick=2, verbose=False)
        cls.server.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()
        ClientConnection.handle_request = cls._original_business

    def setUp(self) -> None:
        self.client = TestClient("127.0.0.1", self.server.port)
        self.addCleanup(self.client.close)

    def test_request_response(self) -> None:
        self.client.send_request(13, split=True)
        message = self.client.read_message(timeout=2.0)
        self.assertIsNotNone(message)
        self.assertEqual(message.type, "response")
        self.assertEqual(message.power, 13)
        self.assertEqual(message.tick, 2)

    def test_sticky_frames_and_split_responses(self) -> None:
        self.server.split_responses = True
        try:
            frame1 = proto.encode_frame(proto.build_request("test", 1))
            frame2 = proto.encode_frame(proto.build_request("test", 2))
            self.client.sock.sendall(frame1 + frame2)
            message1 = self.client.read_message(timeout=2.0)
            message2 = self.client.read_message(timeout=2.0)
            self.assertEqual(message1.power, 1)
            self.assertEqual(message2.power, 2)
        finally:
            self.server.split_responses = False

    def test_keepalive_and_ok(self) -> None:
        self.client.send_keepalive(split=True)
        message = self.client.read_message(timeout=2.0)
        self.assertIsNotNone(message)
        self.assertEqual(message.type, "keepaliveok")

    def test_server_push(self) -> None:
        self.client.send_request(4)
        first = self.client.read_message(timeout=2.0)
        self.assertEqual(first.power, 4)

        sent = self.server.push(7, 5, "test")
        self.assertEqual(sent, 1)
        message = self.client.read_message(timeout=2.0)
        self.assertIsNotNone(message)
        self.assertEqual(message.type, "response")
        self.assertEqual(message.power, 7)
        self.assertEqual(message.tick, 5)

    def test_business_hook_can_rewrite_power_and_tick(self) -> None:
        original = ClientConnection.handle_request

        def custom_business(connection: ClientConnection,
                            message: proto.Message):
            # Example of changing business code: invert power and hold 7 ticks.
            return 15 - message.power, 7

        ClientConnection.handle_request = custom_business
        try:
            self.client.send_request(3)
            message = self.client.read_message(timeout=2.0)
            self.assertIsNotNone(message)
            self.assertEqual(message.type, "response")
            self.assertEqual(message.power, 12)
            self.assertEqual(message.tick, 7)
        finally:
            ClientConnection.handle_request = original

    def test_idle_timeout(self) -> None:
        server = TcpTestServer(port=0, keepalive=1,
                               default_tick=1, verbose=False)
        server.start()
        client = TestClient("127.0.0.1", server.port)
        try:
            self.assertTrue(client.wait_eof(timeout=3.0))
        finally:
            client.close()
            server.stop()


class BusinessCallbackTests(unittest.TestCase):
    """business= 回调路径：独立于 ServerIntegrationTests 的 handle_request 替换。"""

    def _start(self, business) -> tuple[TcpTestServer, TestClient]:
        server = TcpTestServer(port=0, business=business, verbose=False)
        server.start()
        self.addCleanup(server.stop)
        client = TestClient("127.0.0.1", server.port)
        self.addCleanup(client.close)
        return server, client

    def test_business_callback_replaces_inline_logic(self) -> None:
        seen: list[tuple[str, str | None, str]] = []

        def business(message: proto.Message, ctx: BusinessContext):
            seen.append((message.name, ctx.name, ctx.address[0]))
            return 15 - message.power, 9

        server, client = self._start(business)
        client.send_request(3)
        message = client.read_message(timeout=2.0)
        self.assertIsNotNone(message)
        self.assertEqual(message.type, "response")
        self.assertEqual(message.power, 12)
        self.assertEqual(message.tick, 9)
        self.assertEqual(seen, [("test", "test", "127.0.0.1")])

    def test_business_context_push_without_reply(self) -> None:
        def business(message: proto.Message, ctx: BusinessContext):
            ctx.push(11, 7)
            return None  # 不回复，客户端只应收到主动下发的那一条

        server, client = self._start(business)
        client.send_request(1)
        pushed = client.read_message(timeout=2.0)
        self.assertIsNotNone(pushed)
        self.assertEqual((pushed.type, pushed.power, pushed.tick),
                         ("response", 11, 7))

    def test_ticker_thread_pushes_periodically(self) -> None:
        server, client = self._start(None)
        client.send_request(2)
        self.assertIsNotNone(client.read_message(timeout=2.0))  # name 已上报

        stop = threading.Event()

        def ticker() -> None:
            while not stop.wait(0.1):
                server.push(9, 11, name="test")

        thread = threading.Thread(target=ticker, daemon=True)
        thread.start()
        try:
            first = client.read_message(timeout=2.0)
            second = client.read_message(timeout=2.0)
        finally:
            stop.set()
            thread.join(2.0)
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertEqual((first.power, first.tick), (9, 11))
        self.assertEqual((second.power, second.tick), (9, 11))

    def test_business_can_target_and_disconnect_by_name(self) -> None:
        events: list[str] = []

        def business(message: proto.Message, ctx: BusinessContext):
            if message.name == "door":
                connection = ctx.server.connection("lamp")
                if connection is not None:
                    connection.push(3, 4)
                    events.append("pushed")
                    connection.disconnect()
                    events.append("disconnected")
            return 1, 2

        server = TcpTestServer(port=0, business=business, verbose=False)
        server.start()
        self.addCleanup(server.stop)
        lamp = TestClient("127.0.0.1", server.port, name="lamp")
        self.addCleanup(lamp.close)
        door = TestClient("127.0.0.1", server.port, name="door")
        self.addCleanup(door.close)
        lamp.send_request(5)
        self.assertIsNotNone(lamp.read_message(timeout=2.0))
        door.send_request(5)
        self.assertIsNotNone(door.read_message(timeout=2.0))

        pushed = lamp.read_message(timeout=2.0)
        self.assertIsNotNone(pushed)
        self.assertEqual((pushed.power, pushed.tick), (3, 4))
        self.assertTrue(lamp.wait_eof(timeout=2.0))
        self.assertEqual(events, ["pushed", "disconnected"])

    def test_stop_event_set_after_stop(self) -> None:
        server, _ = self._start(None)
        self.assertFalse(server.stop_event.is_set())
        server.stop()
        self.assertTrue(server.stop_event.is_set())


class ConnectionTableTests(unittest.TestCase):
    """name -> 连接对象 的表：连接建立/断开自动反映，可按名字发送与断开。"""

    def setUp(self) -> None:
        self.server = TcpTestServer(port=0, verbose=False)
        self.server.start()
        self.addCleanup(self.server.stop)

    def _connect(self, name: str) -> TestClient:
        client = TestClient("127.0.0.1", self.server.port, name=name)
        self.addCleanup(client.close)
        client.send_request(1)
        self.assertIsNotNone(client.read_message(timeout=2.0))
        return client

    def test_table_tracks_connect_and_disconnect(self) -> None:
        self.assertEqual(self.server.connections_by_name, {})
        self.assertIsNone(self.server.connection("lamp"))

        self._connect("lamp")
        door = self._connect("door")

        table = self.server.connections_by_name
        self.assertEqual(sorted(table), ["door", "lamp"])
        self.assertIs(table["lamp"], self.server.connection("lamp"))
        self.assertEqual(table["door"].name, "door")

        # 业务侧通过连接对象发消息
        self.assertTrue(table["door"].push(9, 7))
        message = door.read_message(timeout=2.0)
        self.assertIsNotNone(message)
        self.assertEqual((message.power, message.tick), (9, 7))

        # 业务侧通过连接对象断开，表里随之消失
        table["lamp"].disconnect()
        self.assertTrue(self.server.connection("lamp") is None)
        self.assertEqual(sorted(self.server.connections_by_name), ["door"])


class ServeSetupHookTests(unittest.TestCase):
    """serve(setup=...) 是业务启动后台线程的唯一入口。"""

    def test_setup_runs_once_and_failure_exits_cleanly(self) -> None:
        seen: list[int] = []

        def setup(server: TcpTestServer) -> None:
            seen.append(server.port)
            raise RuntimeError("boom")

        with contextlib.redirect_stdout(io.StringIO()):
            code = serve(None, ["--port", "0", "--no-log-file", "--no-console"],
                         setup=setup)
        self.assertEqual(code, 1)
        self.assertEqual(len(seen), 1)
        self.assertGreater(seen[0], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)