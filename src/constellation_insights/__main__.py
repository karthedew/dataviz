"""Command entry points for the installed package and python -m."""

from .cli import main
from .cli.notebooks import commands

__all__ = ["commands", "main"]

if __name__ == "__main__":
    main()
