"""A stand-in for BirdNET-Pi's live stream (Icecast on 127.0.0.1:8000), for CI.

While the file given with --mode says "live", /stream plays MP3 without end, as Icecast does while
BirdNET-Pi's livestream service sends it sound (here: silence, in real time). Otherwise /stream is
404, as Icecast answers when nothing is being sent to it; every other path is 404 as well.

    python3 stand-in-icecast.py --mode /tmp/stream-mode [--port 8000]
"""

from __future__ import annotations

import argparse
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# One MPEG-1 Layer III frame of silence: 128 kbit/s at 44.1 kHz (417 bytes, 1152 samples).
FRAME = bytes.fromhex("fffb9064") + bytes(413)
FRAME_S = 1152 / 44100


def handler(mode: Path) -> type[BaseHTTPRequestHandler]:
    class Stream(BaseHTTPRequestHandler):
        def live(self) -> bool:
            try:
                return mode.read_text(encoding="utf-8").strip() == "live"
            except OSError:
                return False

        def do_GET(self) -> None:  # (the name http.server calls)
            if self.path.split("?")[0] != "/stream" or not self.live():
                self.send_error(404, "The file you requested could not be found")
                return
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            started, sent = time.monotonic(), 0
            try:
                while self.live():
                    self.wfile.write(FRAME * 10)
                    sent += 10
                    ahead = started + sent * FRAME_S - time.monotonic()
                    if ahead > 0:
                        time.sleep(ahead)
            except ConnectionError:
                pass  # the listener went away

        def log_message(self, *_args) -> None:
            pass

    return Stream


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--mode", required=True, help='a file holding "live" while the stream plays')
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler(Path(args.mode)))
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
