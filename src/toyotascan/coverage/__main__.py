"""Run with python -m toyotascan.coverage."""

import argparse

from pydantic import ValidationError

from . import Query, Scope
from .study import STUDY


class UniqueField(argparse.Action):
    """Do not silently discard a conflicting vehicle identifier."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            parser.error(f"Supply {option_string} only once")
        setattr(namespace, self.dest, values)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Check offline research leads only. No vehicle support or service decision.",
        allow_abbrev=False,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List references and withdrawal notices")
    check = commands.add_parser("check", help="Look up a research lead", allow_abbrev=False)
    check.add_argument("operation", choices=("dtc", "protocol"))
    check.add_argument("feature", help="Exact code or protocol name, e.g. P0128 or OBDonUDS")
    check.add_argument("--synthetic", action="store_true", help="Keep simulation separate")
    for key in Scope.model_fields:
        check.add_argument(
            "--" + key.replace("_", "-"), action=UniqueField, type=int if key == "year" else str
        )
    args = parser.parse_args(argv)
    if args.command == "list":
        print(STUDY.model_dump_json(indent=2, exclude_none=True))
        return
    try:
        query = Query(
            operation=args.operation,
            feature=args.feature,
            synthetic=args.synthetic,
            scope=Scope(**{key: getattr(args, key) for key in Scope.model_fields}),
        )
    except ValidationError as error:
        parser.error(error.errors()[0]["msg"])
    print(STUDY.lookup(query).model_dump_json(indent=2, exclude_none=True))


if __name__ == "__main__":
    main()
