"""Collect, publish and serve data. Notebook commands pass through to ``ci``."""

import sys


def main():
    if sys.argv[1:2] in (["app"], ["dev"], ["register"], ["check"]):
        from constellation_insights.cli.notebooks import commands

        commands()
    else:
        from .cli import main as run

        run()


if __name__ == "__main__":
    main()
