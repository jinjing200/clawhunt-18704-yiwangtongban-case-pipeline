"""CLI 入口（与契约同名同参数；起始工程转调 legacy.run）。"""
import argparse
import sys

from . import legacy


def main(argv=None):
    parser = argparse.ArgumentParser(prog="pipeline.cli")
    subs = parser.add_subparsers(dest="cmd")
    run = subs.add_parser("run")
    run.add_argument("--input", required=True)
    run.add_argument("--out", required=True)
    run.add_argument("--as-of", dest="as_of", default=None)
    run.add_argument("--incremental", action="store_true")
    run.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    if args.cmd != "run":
        parser.print_usage(sys.stderr)
        return 2
    legacy.run(args.input, args.out, args.as_of)
    return 0


if __name__ == "__main__":
    sys.exit(main())
