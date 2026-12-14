#!/usr/bin/env python3
"""serve-models.py - serve the E5 files to Elasticsearch, with support for partial downloads.

Like "python3 -m http.server", but it also answers HTTP Range requests (206 Partial
Content), so a client that downloads a large file in parts gets the right bytes.
Needs only Python 3.7+.

Usage:   python3 serve-models.py <port> <folder>
Example: python3 serve-models.py 8080 /data/ml-models
"""
import os
import re
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

if len(sys.argv) != 3:
    sys.exit(__doc__)
PORT, ROOT = int(sys.argv[1]), os.path.abspath(sys.argv[2])
RANGE = re.compile(r"bytes=(\d*)-(\d*)$")
CHUNK = 1024 * 1024


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def send_head(self):
        self._range = None
        path = self.translate_path(self.path)
        match = RANGE.match(self.headers.get("Range", "").strip())
        if not match or not os.path.isfile(path):
            return super().send_head()          # whole file, as before
        size = os.path.getsize(path)
        first, last = match.groups()
        if first == "":                          # "bytes=-N": the last N bytes
            start, end = max(0, size - int(last)), size - 1
        else:
            start = int(first)
            end = min(int(last), size - 1) if last else size - 1
        if start >= size or start > end:
            self.send_response(416)
            self.send_header("Content-Range", "bytes */%d" % size)
            self.end_headers()
            return None
        f = open(path, "rb")
        f.seek(start)
        self._range = end - start + 1
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Content-Length", str(self._range))
        self.end_headers()
        return f

    def copyfile(self, source, outputfile):
        left = getattr(self, "_range", None)
        if left is None:
            return super().copyfile(source, outputfile)
        while left > 0:
            data = source.read(min(CHUNK, left))
            if not data:
                break
            outputfile.write(data)
            left -= len(data)

    def end_headers(self):
        if getattr(self, "_range", None) is None:
            self.send_header("Accept-Ranges", "bytes")
        super().end_headers()


print("Serving %s on port %d (Range requests supported)" % (ROOT, PORT), flush=True)
ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
