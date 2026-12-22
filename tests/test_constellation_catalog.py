"""The application's satellites come from the constellation packages it names."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from constellation_insights.config.application import load_app
from constellation_insights.config.registry import load_registry

ROOT = Path(__file__).resolve().parents[1]
JPSS = "constellations/jpss/constellation.toml"


@pytest.fixture
def root(tmp_path):
    shutil.copytree(ROOT / "constellations", tmp_path / "constellations")
    shutil.copytree(ROOT / "notebooks/soh", tmp_path / "notebooks/soh")
    (tmp_path / "power.py").touch()
    return tmp_path


def load(root, constellations, shell="plain"):
    config = root / "app.toml"
    config.write_text(
        f'[app]\ntitle = "A"\nshell = "{shell}"\nconstellations = {constellations}\n'
        '[[app.pages]]\nid = "power"\ntitle = "Power"\nnotebook = "power.py"\n'
    )
    return load_app(config)


def problems(root, constellations):
    with pytest.raises(ValueError) as error:
        load(root, constellations)
    return str(error.value).splitlines()


def edit(root, file, old, new):
    text = (root / file).read_text()
    assert old in text
    (root / file).write_text(text.replace(old, new, 1))


def test_members_follow_the_app_order_and_inherit_from_their_package(root):
    satellites = load(root, ["jpss", "goes-r"]).satellites
    assert list(satellites) == ["43013", "54234", "37849", "60133", "51850"]
    goes = satellites["60133"]
    assert (goes.name, goes.group_name, goes.agency) == ("GOES-19", "GOES-R", "NOAA")
    codes = [instrument.code for instrument in goes.instruments]
    assert codes == ["ABI", "GLM", "EXIS", "SUVI", "SEISS", "MAG"]
    notebook = root / "notebooks/soh/goes_19/notebook.py"
    assert satellites.notebook("60133") == notebook.resolve()
    for name in ("snpp", "Suomi NPP", "37849", 37849):
        assert satellites.resolve(name) == "37849"
    assert satellites.resolve("Landsat 8") is None
    with pytest.raises(KeyError):
        satellites["39084"]


def test_the_catalog_is_read_only_and_can_be_a_cache_key(root):
    first, second = (load(root, ["jpss"]).satellites for _ in range(2))
    assert first == second and hash(first) == hash(second)
    assert first != load(root, ["goes-r"]).satellites
    with pytest.raises(TypeError):
        first["43013"] = None
    with pytest.raises(AttributeError):
        first.members = ()


def test_the_website_selection_is_independent_of_collection(root):
    edit(root, JPSS, 'name = "JPSS"', 'name = "JPSS"\nenabled = false')
    assert "43013" not in load_registry(root / "constellations")
    assert "43013" in load(root, ["jpss"], shell="atlas").satellites


def test_a_satellite_without_a_notebook_stays_in_the_catalog(root):
    edit(root, JPSS, 'soh_notebook = "notebooks/soh/noaa_20/notebook.py"\n', "")
    satellites = load(root, ["jpss"]).satellites
    assert "43013" in satellites and satellites.notebook("43013") is None


def test_unknown_and_unusable_packages(root):
    config = root / "app.toml"
    assert problems(root, ["goes-r", "jps", "metar", "goes-r"]) == [
        (
            f"{config}: app.constellations[1]: "
            "unknown constellation 'jps', did you mean 'jpss'?"
        ),
        (
            f"{config}: app.constellations[2]: "
            "'metar' declares no [satellites.<NORAD id>]. "
            "Ground stations come from the published inventory"
        ),
        f"{config}: app.constellations[3]: goes-r is already listed",
    ]
    for value in ([], '"jpss"'):
        assert problems(root, value) == [
            f"{config}: app.constellations: requires a list of constellation folders"
        ]


def test_one_error_lists_the_problems_of_every_package(root):
    edit(root, JPSS, "[satellites.43013]", "[satellites.60133]")
    edit(
        root,
        "constellations/landsat/constellation.toml",
        'instruments = ["OLI", "TIRS"]',
        'instruments = ["OLI", "TRIS"]',
    )
    assert problems(root, ["goes-r", "jpss", "landsat"]) == [
        (
            f"{JPSS}: satellites.60133: "
            "'60133' is already used in constellations/goes-r/constellation.toml"
        ),
        (
            "constellations/landsat/constellation.toml: "
            "satellites.39084.instruments: 'TRIS': did you mean 'TIRS'?"
        ),
    ]


def test_a_notebook_must_exist_inside_the_project(root, tmp_path_factory):
    file = "constellations/goes-r/constellation.toml"
    at = f"{file}: satellites.60133.soh_notebook: "
    outside = tmp_path_factory.mktemp("outside") / "notebook.py"
    outside.touch()
    notebook = root / "notebooks/soh/goes_19/notebook.py"
    notebook.unlink()
    notebook.symlink_to(outside)
    assert problems(root, ["goes-r"]) == [
        f"{at}notebooks/soh/goes_19/notebook.py is outside the project"
    ]
    edit(root, file, "soh/goes_19/", "soh/goes_99/")
    assert problems(root, ["goes-r"]) == [
        f"{at}notebooks/soh/goes_99/notebook.py does not exist"
    ]
    edit(root, file, "soh/goes_99/notebook.py", "soh/goes_19.py")
    assert problems(root, ["goes-r"]) == [
        f"{at}must be a path like notebooks/soh/goes_19/notebook.py"
    ]


def test_a_plain_project_never_loads_the_declaration_reader(tmp_path):
    (tmp_path / "power.py").touch()
    (tmp_path / "app.toml").write_text(
        '[app]\ntitle = "A"\n'
        '[[app.pages]]\nid = "power"\ntitle = "Power"\nnotebook = "power.py"\n'
    )
    code = """
import sys
from constellation_insights.config.application import load_app
app = load_app("app.toml")
assert not app.satellites and app.layers is None
loaded = [m for m in sys.modules if m.startswith("constellation_insights.")]
assert not {"declare", "science", "store", "imagery"} & {m.split(".")[1] for m in loaded}
assert "numpy" not in sys.modules and "marimo" not in sys.modules
"""
    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, check=True)
