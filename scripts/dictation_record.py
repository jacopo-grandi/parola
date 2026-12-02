"""A local page for recording the dictation test set (PLAN Phase 10, step 0).

The page (``dictation_record.html``, next to this file) shows one prompt at a time from
``prompts.jsonl``; hold the space bar (or the button) to record, release to stop, like the
dictation key will work. Each take is saved as a 16 kHz mono 16-bit wav next to the prompts,
overwriting the previous take of the same prompt, and a line with its details is appended to
``takes.jsonl``. Served only on 127.0.0.1; nothing leaves the machine.

    uv run python scripts/dictation_record.py [--dir data/private/dictation] [--port 8796]

It opens the page in the default browser by itself.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import json
import re
import wave
import webbrowser
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote

PAGE = Path(__file__).with_suffix(".html")

ID = re.compile(r"^[a-z]+-\d+$")


def load_prompts(folder: Path) -> list[dict]:
    lines = (folder / "prompts.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def take_info(path: Path) -> dict:
    if not path.exists():
        return {"recorded": False}
    with wave.open(str(path), "rb") as w:
        return {"recorded": True, "seconds": w.getnframes() / w.getframerate()}


def make_handler(folder: Path):
    ids = {p["id"] for p in load_prompts(folder)}

    class Handler(BaseHTTPRequestHandler):
        def send(self, code: int, body: bytes, kind: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, obj) -> None:
            self.send(200, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/":
                self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/prompts":
                self.send_json(
                    [{**p, **take_info(folder / f"{p['id']}.wav")} for p in load_prompts(folder)]
                )
            elif path.startswith("/audio/") and path.endswith(".wav") and path[7:-4] in ids:
                self.send(200, (folder / path[7:]).read_bytes(), "audio/wav")
            else:
                self.send(404, b"not found", "text/plain")

        def do_PUT(self) -> None:
            path, _, query = self.path.partition("?")
            take = path.removeprefix("/api/take/")
            if not path.startswith("/api/take/") or not ID.match(take) or take not in ids:
                self.send(404, b"unknown prompt", "text/plain")
                return
            params = dict(part.split("=", 1) for part in query.split("&") if "=" in part)
            rate = int(params.get("rate", "16000"))
            if rate != 16000:
                msg = f"the browser recorded at {rate} Hz, not 16000"
                self.send(400, msg.encode(), "text/plain")
                return
            pcm = self.rfile.read(int(self.headers["Content-Length"]))
            buf = BytesIO()
            with wave.open(buf, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(pcm)
            (folder / f"{take}.wav").write_bytes(buf.getvalue())
            info = take_info(folder / f"{take}.wav")
            record = {
                "id": take,
                "seconds": round(info["seconds"], 2),
                "peak": float(params.get("peak", "0")),
                "device": unquote(params.get("device", "")),
                "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
            with (folder / "takes.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            self.send_json(info)

        def log_message(self, fmt: str, *args) -> None:
            pass

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, default=Path("data/private/dictation"))
    parser.add_argument("--port", type=int, default=8796)
    parser.add_argument("--no-open", action="store_true", help="do not open the browser")
    args = parser.parse_args()
    folder = args.dir.resolve()
    url = f"http://127.0.0.1:{args.port}/"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(folder))
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        if not args.no_open:
            webbrowser.open(url)
        raise SystemExit(
            f"Port {args.port} is taken: the recorder is probably already running at "
            f"{url} (opened in the browser). Otherwise pass --port."
        ) from None
    print(f"{url}  (takes in {folder}; Ctrl+C to stop)")
    if not args.no_open:
        webbrowser.open(url)
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()


if __name__ == "__main__":
    main()
