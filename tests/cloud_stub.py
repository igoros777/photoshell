"""A stand-in for the Anthropic, OpenAI and Google APIs on localhost.

Records every request (method, path, headers, JSON body) and answers in each
provider's shape. By default a request with a JSON schema gets an object with
every property the schema requires ("Stub caption", ["stub", "keyword"], ...);
``stub.reply`` may be set to ``f(request, n) -> (status, body, headers)`` (or
None for the default) to answer otherwise.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _schema_of(path, body):
    if path.startswith("/v1/messages"):
        return ((body.get("output_config") or {}).get("format") or {}).get("schema")
    if path.startswith("/v1/chat/completions"):
        return ((body.get("response_format") or {}).get("json_schema") or {}).get("schema")
    if ":generateContent" in path:
        return (body.get("generationConfig") or {}).get("responseJsonSchema")
    return None


def _value(name, prop):
    kind = prop.get("type")
    if kind == "array":
        return ["stub", "keyword"]
    if kind in ("integer", "number"):
        return 7
    if kind == "object":
        return {k: _value(k, v) for k, v in (prop.get("properties") or {}).items()}
    return "Stub " + name


def default_answer(path, body):
    schema = _schema_of(path, body)
    if not schema:
        return "stub text"
    return json.dumps({k: _value(k, v) for k, v in (schema.get("properties") or {}).items()})


def wrap(path, text, usage=(1000, 100)):
    """``text`` in the provider's response shape for ``path``."""
    if path.startswith("/v1/messages"):
        return {"content": [{"type": "text", "text": text}],
                "usage": {"input_tokens": usage[0], "output_tokens": usage[1]}}
    if path.startswith("/v1/chat/completions"):
        return {"choices": [{"message": {"content": text}}],
                "usage": {"prompt_tokens": usage[0], "completion_tokens": usage[1]}}
    return {"candidates": [{"content": {"parts": [{"text": text}]}}],
            "usageMetadata": {"promptTokenCount": usage[0], "candidatesTokenCount": usage[1]}}


def models(path):
    if path.startswith("/v1beta/models"):
        return {"models": [{"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]}]}
    return {"data": [{"id": "claude-haiku-5-5"}, {"id": "gpt-5.4-mini"}]}


class CloudStub:
    def __init__(self):
        self.requests = []
        self.reply = None
        self._lock = threading.Lock()
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _answer(self, method):
                length = int(self.headers.get("content-length") or 0)
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw) if raw else None
                request = {"method": method, "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                           "body": body}
                with stub._lock:
                    stub.requests.append(request)
                    n = len(stub.requests)
                got = stub.reply(request, n) if stub.reply else None
                if got is None:
                    if method == "GET":
                        got = (200, models(self.path), {})
                    else:
                        got = (200, wrap(self.path, default_answer(self.path, body or {})), {})
                status, payload, headers = got
                data = json.dumps(payload).encode() if not isinstance(payload, (bytes, str)) else (
                    payload.encode() if isinstance(payload, str) else payload)
                self.send_response(status)
                self.send_header("content-type", "application/json")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                self._answer("POST")

            def do_GET(self):
                self._answer("GET")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def posts(self):
        return [r for r in self.requests if r["method"] == "POST"]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
