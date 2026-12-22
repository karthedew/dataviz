"""Dispatch notebook authoring and operational commands without eager data imports."""

import sys


def main():
    if sys.argv[1:2] in (["app"], ["dev"], ["register"], ["check"]):
        from .notebooks import commands

        commands()
    else:
        from .legacy import main as run

        run()
