"""Stand-in for the Sprites gateway with the documented Deepgram, Pinecone and Box shapes. For tests only."""
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

TRANSCRIPT = "Computer-made test words, not a real answer."


class State:
    def __init__(self):
        self.down: set[str] = set()   # partners that answer 503
        self.calls: list[str] = []
        self.index = False
        self.vectors: dict[str, dict[str, list[float]]] = {}
        self.files: dict[str, tuple[str, bytes]] = {}
        self.folder = False


def handler(state: State):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, body):
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def handle_any(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            url = urlsplit(self.path)
            _, partner, path = url.path.split("/", 2)
            state.calls.append(f"{partner} {self.command} /{path}")
            if self.headers.get("Authorization"):
                return self.reply(400, {"error": "the app must not send credentials"})
            if partner in state.down:
                return self.reply(503, {})
            return getattr(self, partner)(self.command, "/" + path, parse_qs(url.query), body)

        do_GET = do_POST = do_PUT = do_DELETE = handle_any

        def deepgram(self, method, path, q, body):
            assert (method, path) == ("POST", "/v1/listen") and q["model"] == ["nova-3"] and body
            self.reply(200, {"results": {"channels": [{"alternatives": [{"transcript": TRANSCRIPT, "confidence": 0.9}]}]}})

        def pinecone(self, method, path, q, body):
            data = json.loads(body or b"{}")
            if path == "/indexes" and method == "POST":
                assert data["dimension"] == 512 and data["metric"] == "cosine" and data["spec"]["serverless"]
                state.index = True
                return self.reply(201, {"name": data["name"]})
            if not state.index:
                return self.reply(404, {})
            if path == "/indexes/oldhands":
                return self.reply(200, {"name": "oldhands", "status": {"ready": True}})
            space = state.vectors.setdefault(data.get("namespace") or q["namespace"][0], {})
            action = path.removeprefix("/indexes/oldhands")
            if action == "/vectors/upsert":
                space.update({v["id"]: v["values"] for v in data["vectors"]})
                return self.reply(200, {"upsertedCount": len(data["vectors"])})
            if action == "/vectors/fetch":
                return self.reply(200, {"vectors": {i: {"id": i} for i in q["ids"] if i in space}})
            if action == "/vectors/delete":
                for i in data["ids"]:
                    space.pop(i, None)
                return self.reply(200, {})
            assert action == "/query"
            scored = sorted(((sum(a * b for a, b in zip(v, data["vector"])), i) for i, v in space.items()), reverse=True)
            return self.reply(200, {"matches": [{"id": i, "score": s} for s, i in scored[: data["topK"]]]})

        def box(self, method, path, q, body):
            if (method, path) == ("POST", "/2.0/folders"):
                if state.folder:
                    return self.reply(409, {"code": "item_name_in_use", "context_info": {"conflicts": [{"id": "77"}]}})
                state.folder = True
                return self.reply(201, {"id": "77"})
            if (method, path) == ("POST", "/upload/files/content"):
                edge = self.headers["Content-Type"].split("boundary=")[1].encode()
                first, second = body.split(b"--" + edge)[1:3]
                assert b'name="attributes"' in first and b'name="file"' in second  # Box needs this order
                attributes = json.loads(first.split(b"\r\n\r\n", 1)[1])
                assert attributes["parent"]["id"] == "77"
                content = second.split(b"\r\n\r\n", 1)[1][:-2]
                for fid, (name, _) in state.files.items():
                    if name == attributes["name"]:
                        return self.reply(409, {"code": "item_name_in_use", "context_info": {"conflicts": {"id": fid}}})
                fid = str(1000 + len(state.files))
                state.files[fid] = (attributes["name"], content)
                return self.reply(201, {"entries": [{"id": fid}]})
            if path == "/2.0/folders/77/items":
                return self.reply(200, {"total_count": len(state.files), "entries": [
                    {"type": "file", "id": i, "name": n} for i, (n, _) in state.files.items()][int(q["offset"][0]):]})
            if m := re.fullmatch(r"/2.0/files/(\d+)/content", path):
                return self.reply(200, state.files[m[1]][1])
            return self.reply(403, {"error": "the connector does not forward this"})

    return Handler


def start(port=0):
    state = State()
    server = ThreadingHTTPServer(("127.0.0.1", port), handler(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return state, server, f"http://127.0.0.1:{server.server_port}"


def install(folder, base):
    """Put a `sprite-env` command in `folder` that answers like the real one."""
    tool = folder / "sprite-env"
    tool.write_text(f"""#!{sys.executable}
import json, sys
name = sys.argv[3]
print(json.dumps({{"match": "connected", "connector": {{"provider": name, "gateway_base_url": "{base}/" + name}}}}))
""")
    tool.chmod(0o755)
