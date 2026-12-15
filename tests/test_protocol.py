import io
import json
import unittest
from http.client import HTTPMessage
from unittest.mock import patch
from urllib.error import HTTPError

from opentool_python.client.exceptions import OpenToolServerCallException
from opentool_python.client.opentool_client import OpenToolClient
from opentool_python.dto import JsonRPCHttpRequestBody
from opentool_python.llm.model import FunctionCall
from opentool_python.model.opentool import OpenTool
from opentool_python.server.cli_tool import CliTool
from opentool_python.server.opentool_server import OpenToolServer, _request_body


class MockTool(CliTool):
    def call(self, name, arguments):
        return {}


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.client = OpenToolClient(tool_host="localhost", tool_port=17001)

    def test_defaults_and_request(self):
        server = OpenToolServer(MockTool())
        server.init_cli()
        self.assertEqual((server.port, server.prefix, server.version), (17001, "/opentool", "N/A"))
        body = JsonRPCHttpRequestBody(method="echo", params=None, id="one").to_json()
        self.assertEqual(body, {"jsonrpc": "2.0", "id": "one", "method": "echo"})
        for key, bad in (("id", 1), ("params", []), ("jsonrpc", 2)):
            with self.assertRaises(ValueError):
                JsonRPCHttpRequestBody.from_json({**body, key: bad})

    @patch("urllib.request.urlopen")
    def test_load_missing_is_explicit(self, send):
        for code in ("TOOL_NOT_FOUND", "other"):
            send.side_effect = HTTPError("url", 404, "", {}, io.BytesIO(json.dumps({"code": code}).encode()))
            if code == "TOOL_NOT_FOUND":
                self.assertIsNone(self.client.load())
            else:
                with self.assertRaises(OpenToolServerCallException):
                    self.client.load()
        send.side_effect = None
        for value in ({"code": 404, "message": "Json Parser NOT implement"}, {"code": "TOOL_NOT_FOUND"}, []):
            send.return_value.__enter__.return_value.read.return_value = json.dumps(value).encode()
            with self.assertRaises(ValueError):
                self.client.load()

    def test_schema_round_trip_and_validation(self):
        doc = {"opentool": "2.0.0", "info": {"title": "Test", "version": "1"},
               "schemas": {"Limit": {"oneOf": [{"type": "integer", "minimum": 10}, {"type": "null"}], "x-id": 1}},
               "functions": [{"name": "read", "description": "Read", "parameters": [
                   {"name": "n", "schema": {"$ref": "#/schemas/Limit"}}],
                   "stream": {"data": {"name": "v", "schema": False}}}]}
        tool = OpenTool.from_json(doc)
        function = tool.functions[0]
        n = function.parameters[0]
        self.assertFalse(n.required)
        self.assertFalse(n.schema.is_valid(9))
        self.assertTrue(n.schema.is_valid(10))
        self.assertFalse(function.stream["data"].schema.is_valid(None))
        self.assertEqual(tool.to_json()["schemas"], doc["schemas"])
        self.assertEqual(n.schema.to_json(), {"$ref": "#/schemas/Limit"})
        with self.assertRaises(ValueError):
            OpenTool.from_json({**doc, "schemas": {}})
        with self.assertRaises(ValueError):
            OpenTool.from_json({**doc, "opentool": 2})

    def test_stream_completion_and_error(self):
        call = FunctionCall(id="a", name="read", arguments={})
        events = []
        frames = [("start", {"start": "read"}), ("data", {"jsonrpc": "2.0", "id": "a", "result": {}})]
        with patch.object(self.client, "_stream_call_json_rpc_http", return_value=frames + [("done", {"done": "read"})]):
            self.client.stream_call(call, lambda name, _: events.append(name))
        self.assertEqual(events, ["start", "data", "done"])
        with patch.object(self.client, "_stream_call_json_rpc_http", return_value=[("error", {"code": 500, "message": "bad", "id": "a"})]):
            with self.assertRaisesRegex(OpenToolServerCallException, "bad"):
                self.client.stream_call(call, lambda *_: self.fail("Unexpected event"))

    def test_chunked_dart_stream_request(self):
        headers = HTTPMessage()
        headers["Transfer-Encoding"] = "chunked"
        payload = '{"method":"你好"}'.encode()
        chunks = [payload[:12], payload[12:]]
        stream = io.BytesIO(b"".join(b"%x;test=1\r\n%s\r\n" % (len(c), c) for c in chunks)
                            + b"0\r\nX-Trailer: 1\r\n\r\nnext")
        self.assertEqual(_request_body(headers, stream), payload)
        self.assertEqual(stream.read(), b"next")
        for malformed in (b"zz\r\n", b"a\r\nabc", b"1\r\naXX", b"0\r\n"):
            with self.assertRaises(ValueError):
                _request_body(headers, io.BytesIO(malformed))
        headers["Content-Length"] = "1"
        with self.assertRaises(ValueError):
            _request_body(headers, io.BytesIO(b"0\r\n\r\n"))

    def test_http_stream_frames_and_stop(self):
        from http.server import ThreadingHTTPServer
        from threading import Event, Thread
        from opentool_python.server.cli_arguments import CliArguments

        ready = Event()

        class LocalServer(ThreadingHTTPServer):
            def serve_forever(self, poll_interval=0.1):
                ready.set()
                super().serve_forever(poll_interval)

        class StreamingTool(MockTool):
            def stream_call(self, name, arguments, on_event):
                on_event("data", {"text": "中文"})
                if name == "fail":
                    on_event("error", {"code": 500, "message": "failed"})

        args = CliArguments(["--opentoolServerHost", "127.0.0.1", "--opentoolServerPort", "0"])
        server = OpenToolServer(StreamingTool(), args)
        with patch("opentool_python.server.opentool_server.ThreadingHTTPServer", LocalServer):
            thread = Thread(target=server.start, daemon=True)
            thread.start()
            self.assertTrue(ready.wait(timeout=5))
            try:
                client = OpenToolClient(tool_host="127.0.0.1", tool_port=server._server.server_port)
                self.assertIsNone(client.load())
                events = []
                client.stream_call(FunctionCall("id", "read", {}), lambda name, item: events.append((name, item.result)))
                self.assertEqual(events, [("start", {"start": "read"}), ("data", {"text": "中文"}), ("done", {"done": "read"})])
                with self.assertRaisesRegex(OpenToolServerCallException, "failed"):
                    client.stream_call(FunctionCall("id", "fail", {}), lambda *_: None)
                self.assertEqual(client.stop().status, "stopped")
                thread.join(timeout=5)
                self.assertFalse(thread.is_alive())
            finally:
                if thread.is_alive():
                    server.stop()
