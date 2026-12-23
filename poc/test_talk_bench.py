"""talk-bench.sh against a fake llama-server: a row and the lines come out, the server is stopped, and each refusal says why."""
import json, os, socket, subprocess, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
FAKE = '''#!/usr/bin/env python3
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
a = sys.argv
open(a[a.index("-m") + 1] + ".args", "w").write(" ".join(a[1:]))
if "--device broken" in " ".join(a): sys.exit("no such device")
class H(BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def answer(self, kind, body):
        self.send_response(200); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self): self.answer("application/json", b'{"status":"ok"}')
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.answer("text/event-stream", b'data: ' + json.dumps({"choices": [{"delta": {"content": "What a fight!"}}]}).encode() + b"\\n\\ndata: [DONE]\\n\\n")
HTTPServer(("127.0.0.1", int(a[a.index("--port") + 1])), H).serve_forever()
'''


class TalkBench(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        (self.d / "llama").write_text(FAKE)
        (self.d / "llama").chmod(0o755)
        (self.d / "m.gguf").write_text("model")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]

    def bench(self, *args, **env):
        e = {**os.environ, "LLAMA": str(self.d / "llama"), "PORT": str(self.port), "OUT": str(self.d / "out"), "WAIT": "20", **env}
        return subprocess.run(["bash", str(HERE / "talk-bench.sh"), *args], env=e, capture_output=True, text=True, timeout=60)

    def test_a_row_and_the_lines(self):
        r = self.bench(str(self.d / "m.gguf"), "cpu", "4")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("| m.gguf, cpu |", r.stdout)
        lines = json.loads((self.d / "out/lines.json").read_text())
        self.assertEqual(lines["tries"], len(lines["lines"]))
        self.assertIn("--device none -ngl 0 -t 4", (self.d / "m.gguf.args").read_text())
        with socket.socket() as s:   # the server it started is gone
            self.assertNotEqual(s.connect_ex(("127.0.0.1", self.port)), 0)

    def test_refusals(self):
        for args, env, why in (((str(self.d / "none.gguf"),), {}, "no model file"), ((str(self.d / "m.gguf"),), {"LLAMA": "/none"}, "no llama-server"),
                               ((str(self.d / "m.gguf"), "broken"), {}, "the server stopped")):
            r = self.bench(*args, **env)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(why, r.stderr)
        self.assertEqual(self.bench().returncode, 2)


if __name__ == "__main__":
    unittest.main()
