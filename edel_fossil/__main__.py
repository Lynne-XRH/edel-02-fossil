"""File CLI and lab entry point."""
import argparse
import sys
from pathlib import Path

from .capsule import MAX_DATA, MAX_FILE, Refused, decode, digest, encode, unpack
from .lab import serve
from .matrix import printable


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m edel_fossil")
    commands = parser.add_subparsers(dest="cmd")
    web = commands.add_parser("serve", help="start the offline lab")
    web.add_argument("--port", type=int, default=0)
    web.add_argument("--no-browser", action="store_true")
    for name in ("encode", "decode", "svg", "inspect"):
        p = commands.add_parser(name)
        p.add_argument("input", type=Path)
        if name != "inspect":
            p.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.cmd in (None, "serve"):
            serve(getattr(args, "port", 0), not getattr(args, "no_browser", False))
            return 0
        limit = MAX_DATA if args.cmd == "encode" else MAX_FILE
        with args.input.open("rb") as f:
            data = f.read(limit + 1)
        if len(data) > limit:
            raise ValueError(f"input exceeds {limit} bytes")
        if args.cmd == "inspect":
            cap = unpack(data)
            print(f"Intact headers: {cap.intact} (payload not checked)")
            print(cap.bootstrap.decode("ascii"))
            return 0
        if args.cmd == "encode":
            out = encode(data).pack()
        elif args.cmd == "decode":
            out = decode(data)
        else:
            out = printable(unpack(data))
        # Do not open a destination before complete verification. No overwrite.
        with args.output.open("xb") as f:
            f.write(out)
        print(f"{len(out)} bytes  sha256={digest(out)}  {args.output}")
        return 0
    except Refused as exc:
        print(f"REFUSED: {exc.reason}", file=sys.stderr)
        for item in exc.blocks:
            print("block {block} [{start},{end}) {reason}".format(**item), file=sys.stderr)
        return 2
    except (OSError, ValueError, OverflowError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
