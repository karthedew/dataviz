"""Command entry point for the installed package and python -m."""

from .cli.notebooks import commands

__all__ = ["commands"]

if __name__ == "__main__":
    commands()
