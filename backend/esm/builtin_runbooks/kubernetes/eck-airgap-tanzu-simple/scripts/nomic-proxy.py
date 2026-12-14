#!/usr/bin/env python3
"""nomic-proxy.py - relay HTTP requests from the Elasticsearch cluster to the nomic URL.

Runs on the Linux computer, needs only Python 3.7+ (no extra packages).

Usage:   python3 nomic-proxy.py <listen-port> <nomic-base-url>
Example: python3 nomic-proxy.py 11434 http://nomic.other-env.example:11434

Elasticsearch then calls http://<linux-computer-ip>:<listen-port>/v1/embeddings,
and the relay forwards the request (body and headers, including any API key) to
<nomic-base-url>/v1/embeddings and sends the answer back.
"""
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

if len(sys.argv) != 3:
    sys.exit(__doc__)

PORT = int(sys.argv[1])
TARGET = sys.argv[2].rstrip("/")
# Headers that belong to one connection and must not be passed on.
HOP = {"host", "connection", "keep-alive", "transfer-encoding", "te", "trailer",
       "upgrade", "proxy-authorization", "proxy-authenticate", "content-length"}


class Relay(BaseHTTPRequestHandler):
    def _forward(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        req = urllib.request.Request(TARGET + self.path, data=body, headers=headers,
                                     method=self.command)
        try:
            resp = urllib.request.urlopen(req, timeout=120)
            status = resp.status
        except urllib.error.HTTPError as err:      # nomic answered with an error: pass it on
            resp, status = err, err.code
        except Exception as err:                   # nomic not reachable
            self.send_error(502, "nomic not reachable: %s" % err)
            return
        data = resp.read()
        self.send_response(status)
        for k, v in resp.headers.items():
            if k.lower() not in HOP:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = _forward

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))


print("Relaying 0.0.0.0:%d -> %s" % (PORT, TARGET), flush=True)
ThreadingHTTPServer(("0.0.0.0", PORT), Relay).serve_forever()
