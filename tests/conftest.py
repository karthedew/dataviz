"""Tests never read or clean the data that this computer collected in .local."""

import os
import tempfile

# Set before any test module is imported, so that no fixture can come first.
_scratch = tempfile.TemporaryDirectory(prefix="constellation-tests-")
os.environ["CONSTELLATION_INSIGHTS_STORE"] = f"{_scratch.name}/atlas"
os.environ["CONSTELLATION_INSIGHTS_LAKE"] = f"{_scratch.name}/lake"
