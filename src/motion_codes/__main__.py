"""Train gesture profiles and exercise the workshop bench."""

import argparse
from contextlib import closing
import json
import sys

from .application import Workstation, serve
from .axes import Grid
from .captures import CaptureSet
from .diagnostics.performance import batch_profile, permute_fits, time_fits
from .diagnostics.sample import tour
from .reducer import summarize


def main():
    parser = argparse.ArgumentParser(prog="motion_codes")
    parser.add_argument("--db", default="wristbands.sqlite3")
    commands = parser.add_subparsers(dest="task", required=True)
    commands.add_parser("demo")
    request = commands.add_parser("request")
    request.add_argument("route")
    request.add_argument("body", nargs="?", default="{}")
    server = commands.add_parser("serve")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8080)
    importer = commands.add_parser("fit-csv")
    importer.add_argument("grid")
    importer.add_argument("recording")
    importer.add_argument("--chunk", type=int, default=64)
    checks = {"bench": time_fits, "fuzz": permute_fits, "chunk-profile": batch_profile}
    for name in checks:
        command = commands.add_parser(name)
        command.add_argument("--count", type=int, default=255)
        command.add_argument("--seed", type=int, default=47)
        command.add_argument("--dimensions", type=int, default=2)
        command.add_argument("--trials", type=int, default=5)
        command.add_argument("--chunk", type=int, default=11)
    args = parser.parse_args()
    try:
        if args.task == "serve":
            serve(args.db, args.host, args.port)
            return 0
        if args.task in ("bench", "fuzz"):
            result = checks[args.task](args.count, args.seed, args.dimensions, args.trials, args.chunk)
        elif args.task == "chunk-profile":
            result = batch_profile(args.count, args.seed, args.dimensions, [1, args.chunk, 64])
        elif args.task == "fit-csv":
            with open(args.grid, encoding="utf-8") as stream:
                grid = Grid.read(json.load(stream))
            with open(args.recording, newline="", encoding="utf-8-sig") as stream:
                supplies = CaptureSet.from_csv(stream, grid.width)
            result = summarize(supplies, grid, args.chunk, ())
        else:
            with closing(Workstation(args.db)) as desk:
                result = tour(desk.call) if args.task == "demo" else desk.call(args.route, json.loads(args.body))
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 1 if isinstance(result, dict) and result.get("matched") is False else 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
