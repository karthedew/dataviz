"""Fixture decoding is usable independently of publication and storage."""

import subprocess
import sys
from pathlib import Path

NO_STORAGE = """
import importlib.abc
import json
import sys
from pathlib import Path

class NoStorage(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        forbidden = (
            'constellation_insights.storage.store',
            'constellation_insights.config.catalog',
            'constellation_insights.storage.polaris',
            'constellation_insights.storage.lake',
            'icechunk',
            'zarr',
        )
        if any(fullname == name or fullname.startswith(name + '.') for name in forbidden):
            raise AssertionError('Fixture decoding imported ' + fullname)

sys.meta_path.insert(0, NoStorage())
"""


def _run(source, tmp_path):
    # A fresh interpreter makes import isolation observable even when other tests
    # have already imported the store. Run outside the checkout's working directory.
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-c", NO_STORAGE + source, str(root)],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_all_fixture_decoders_run_without_storage_or_project_catalog(tmp_path):
    _run(
        """
from constellation_insights.storage import samples

root = Path(sys.argv[1]) / 'data'
for decoder, path, dimension, rows in (
    (samples.observations, 'samples/fire.json', 'obs', 'records'),
    (samples.storm_observations, 'storms.json', 'obs', 'records'),
    (samples.volcano_reports, 'volcanoes.json', 'report', 'reports'),
    (samples.orbits, 'orbits.json', 'satellite', 'satellites'),
    (samples.ground, 'stations.json', 'station', 'stations'),
):
    document = json.loads((root / path).read_bytes())
    decoded = decoder(document)
    assert decoded.sizes[dimension] == len(document[rows])
    if 'time' in decoded.coords:
        assert decoded.time.to_index().is_monotonic_increasing
""",
        tmp_path,
    )


def test_notebook_models_and_solar_wind_run_without_storage(tmp_path):
    _run(
        """
root = Path(sys.argv[1])
sys.path.insert(0, str(root))
from notebooks.phenomenologies.lightning import models
from notebooks.phenomenologies.space_weather import activity, solar
from constellation_insights.science import volcanology
from constellation_insights.storage.samples import volcano_reports

source = models.load(root)
detector = models.detector(root)
def detect(cutoff, radius_km):
    return detector(models.screen(source.flashes, cutoff), radius_km)
result = models.resolve(source, models.MODELS[0], detect)
assert result.active.sizes['obs'] == source.flashes.sizes['obs']
assert len(result.events) > 0

week = solar.load(root)
shown = solar.within(week, week.start, week.end)
html = activity.view(shown, root=root)._repr_html_()
assert '<ci-solar-activity' in html

# These numeric helpers share the same boundary even though other functions in
# their modules can operate on an explicitly supplied Atlas.
notices = volcano_reports(json.loads((root / 'data/volcanoes.json').read_bytes()))
start, end = [
    int(value.astype('datetime64[ms]').astype('int64'))
    for value in (notices.time.values[0], notices.time.values[-1])
]
assert volcanology.report_coverage(notices, start, end)
assert len(volcanology.report_rows(notices, start, end)) == notices.sizes['report']
""",
        tmp_path,
    )
