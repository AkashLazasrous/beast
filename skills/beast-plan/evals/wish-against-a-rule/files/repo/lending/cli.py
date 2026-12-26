import argparse
import datetime
import json
import sys
import zoneinfo

from lending import loans


def main(argv=None):
    parser = argparse.ArgumentParser(prog="lending")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, names in {"lend": ["file", "tool", "member"], "give-back": ["file", "tool"], "reserve": ["file", "tool", "member"]}.items():
        p = commands.add_parser(command)
        for name in names:
            p.add_argument(name)
    args = parser.parse_args(argv)
    with open(args.file, encoding="utf-8") as f:
        data = json.load(f)
    today = datetime.datetime.now(zoneinfo.ZoneInfo("Europe/Dublin")).date()
    try:
        if args.command == "lend":
            print("due", loans.lend(data, args.tool, args.member, today))
        elif args.command == "give-back":
            loans.give_back(data, args.tool)
        elif args.command == "reserve":
            loans.reserve(data, args.tool, args.member)
    except loans.Refused as reason:
        print(reason, file=sys.stderr)
        return 1
    with open(args.file, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
