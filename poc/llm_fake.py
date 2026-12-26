#!/usr/bin/env python3
"""A model's server that is not one: OpenAI's chat API with a fixed answer and a fixed bill (100 tokens in, 20 out), for poc-llm and the tests.
    llm_fake.py <address> <port> <log>     the log has a line of JSON per question: the credential it came with, the model, what else was asked
    FAKE_SAYS='{"do": "hunt"}'             what it answers"""
import http.server
import json
import os
import sys

LOG = open(sys.argv[3], "a", buffering=1) if len(sys.argv) > 3 else sys.stderr


class Fake(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        print(json.dumps({"auth": self.headers.get("Authorization"), **{k: v for k, v in b.items() if k != "messages"}}), file=LOG)
        out = json.dumps({"id": "x", "object": "chat.completion", "created": 1, "model": b.get("model"), "choices": [{"index": 0, "finish_reason": "stop", "message": {
            "role": "assistant", "content": os.environ.get("FAKE_SAYS", "hello from the model")}}], "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


http.server.ThreadingHTTPServer((sys.argv[1], int(sys.argv[2])), Fake).serve_forever()
