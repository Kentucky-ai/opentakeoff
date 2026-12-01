#!/usr/bin/env python3
"""A static file server that logs every request as one JSON line {path, install} (install = the X-OT-Install header
or null). It stands in for the GitHub release host AND for the Kentucky AI platform's update endpoint in
test-update-channels.sh, which then checks which of them got the install ID.

    update_stub_server.py --port 8932 --dir <folder> --log <file> [--alias stable.json=latest.json] [--status 500]

--alias serves <name> from another file (the platform's /stable.json from latest.json); --status makes every request
answer with that HTTP status (a platform that is down).
"""
import argparse
import functools
import http.server
import json
import urllib.parse


class Handler(http.server.SimpleHTTPRequestHandler):
    aliases: dict = {}
    status = 0
    log_file = ""

    def do_GET(self):  # noqa: N802
        parsed = urllib.parse.urlsplit(self.path)
        with open(self.log_file, "a") as f:
            f.write(json.dumps({"path": self.path, "install": self.headers.get("X-OT-Install")}) + "\n")
        if self.status:
            self.send_response(self.status); self.end_headers(); return
        name = parsed.path.lstrip("/")
        if name in self.aliases:
            self.path = "/" + self.aliases[name]
        return super().do_GET()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--alias", action="append", default=[])
    ap.add_argument("--status", type=int, default=0)
    a = ap.parse_args()
    Handler.aliases = dict(x.split("=", 1) for x in a.alias)
    Handler.status = a.status
    Handler.log_file = a.log
    http.server.ThreadingHTTPServer(("127.0.0.1", a.port), functools.partial(Handler, directory=a.dir)).serve_forever()
