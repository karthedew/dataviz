import json

import icechunk as ic
import pytest

from dataviz import plots
from dataviz.registry import apply_registry, load_registry
from dataviz.store import SAMPLES, Atlas, ingest

PACKAGE = """
name = "Example"
agency = "NOAA"
color = "#abcdef"
phenomena = ["lightning"]

[model]
deck = "boom"
panels = 2

[instruments.GLM]
name = "Geostationary Lightning Mapper"
description = "Flashes"

[satellites.60133]
name = "Eastern"
aliases = ["GOES-19"]
summary = "Lightning over the Americas"
url = "https://www.noaa.gov/"
model = {panels=4}
"""


def package(root, data=PACKAGE, folder="example"):
    directory = root / folder
    directory.mkdir()
    (directory / "constellation.toml").write_text(data)


def test_custom_package_publishes_a_renamed_platform_without_changing_notebooks(
    tmp_path,
):
    package(tmp_path)
    fleet = load_registry(tmp_path)
    repo = ic.Repository.create(ic.in_memory_storage())
    atlas = Atlas(repo, ingest(repo, registry=fleet))
    model = plots.replay(atlas, ["lightning"], constellations=["Example"]).model
    (sat,) = model["orbits"]["satellites"]
    assert sat["feed"] == "CATNR=60133"
    assert sat["name"] == "Eastern" and sat["color"] == "#abcdef"
    assert sat["model"] == {"deck": "boom", "panels": 4}
    assert sat["mission"]["instruments"][0]["code"] == "GLM"
    assert sat["mission"]["summary"] == "Lightning over the Americas"
    assert sat["related_notebooks"] == [
        {"page": "lightning", "query": "", "title": "Lightning"}
    ]
    assert len(sat["positions"]) == 3361
    first = atlas.study("lightning").isel(obs=slice(0, 1))
    assert atlas.link_orbits(first).replayable.item()
    with pytest.raises(ValueError, match="Select constellations"):
        plots.earth(atlas.read("orbits"), constellations=["Unknown"])


def test_related_notebooks_inherit_or_replace_group_links(tmp_path):
    links = """
related_notebooks = [
    "space_weather",
    { page = "space_weather", title = "Flares", params = { view = "flares", flare = "A&B + #2" } },
    { title = "External study", url = "https://example.org/study?view=story#report" },
]
"""
    package(
        tmp_path,
        links
        + PACKAGE
        + """
[satellites.51850]
name = "Western"
related_notebooks = [{ page = "volcanology", params = { radius = 25 } }]

[satellites.43226]
name = "Standby"
related_notebooks = []
""",
    )
    fleet = load_registry(tmp_path)
    assert fleet["60133"]["related_notebooks"] == [
        {"page": "space_weather", "title": "Space weather", "query": ""},
        {
            "page": "space_weather",
            "title": "Flares",
            "query": "flare=A%26B+%2B+%232&view=flares",
        },
        {
            "title": "External study",
            "url": "https://example.org/study?view=story#report",
        },
    ]
    assert fleet["51850"]["related_notebooks"] == [
        {"page": "volcanology", "title": "Volcanology", "query": "radius=25"}
    ]
    assert fleet["43226"]["related_notebooks"] == []
    assert all(sat["phenomena"] == ["lightning"] for sat in fleet.values())


def test_without_links_each_satellite_uses_its_own_phenomena(tmp_path):
    package(tmp_path, PACKAGE + 'phenomena = ["fire", "weather"]\n')
    assert load_registry(tmp_path)["60133"]["related_notebooks"] == [
        {"page": "fire", "title": "Fire & Thermal Anomalies", "query": ""},
        {"page": "weather", "title": "Weather", "query": ""},
    ]


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org/",
        "javascript:alert(1)",
        "https:///missing-host",
        "https://reader:secret@example.org/",
        "https://example.org/bad path",
        r"https://example.org\other",
    ],
)
def test_rejects_unsafe_external_notebook_urls(tmp_path, url):
    link = f'{{ title = "Other", url = {json.dumps(url)} }}'
    package(tmp_path, PACKAGE + f"related_notebooks = [{link}]\n")
    with pytest.raises(ValueError, match="notebook URL"):
        load_registry(tmp_path)


@pytest.mark.parametrize(
    ("links", "error"),
    [
        ('"weather"', "must be an array"),
        ('["unknown"]', "unknown notebook page"),
        ('[{ url = "https://example.org/" }]', "notebook title"),
        ('[{ url = "https://example.org/", page = "fire" }]', "unknown field"),
        ('[{ page = "fire", params = { enabled = true } }]', "notebook params"),
        ('[{ page = "fire", params = { "" = 1 } }]', "notebook params"),
        ('["weather", { page = "weather", title = "Another" }]', "duplicate"),
        (
            (
                '[{ page = "fire", params = { a = 1, b = 2 } }, '
                '{ page = "fire", params = { b = 2, a = 1 } }]'
            ),
            "duplicate related notebook",
        ),
    ],
)
def test_rejects_invalid_related_notebook_definitions(tmp_path, links, error):
    package(tmp_path, f"related_notebooks = {links}\n" + PACKAGE)
    with pytest.raises(ValueError, match=error):
        load_registry(tmp_path)


@pytest.mark.parametrize(
    ("old", "new", "error"),
    [
        ("#abcdef", "red", "color"),
        ("boom", "unknown", "model.deck"),
        ("panels=4", "panels=42", "panels"),
        ("lightning", "missing", "unknown phenomenon"),
        ("https://", "file://", "HTTPS"),
        ("aliases", "alias", "unknown field"),
        ("aliases", "instruments", "undeclared instruments"),
        ("GOES-19", "60133", "conflicts"),
        ("GOES-19", "EASTERN", "duplicate name"),
        ("aliases", "feed", "feed"),
        ('aliases = ["GOES-19"]', 'feed = "CATNR=123"', "feed"),
        ('name = "Example"', 'feed = "bad"\nname = "Example"', "feed"),
    ],
)
def test_registry_rejects_invalid_packages(tmp_path, old, new, error):
    package(tmp_path, PACKAGE.replace(old, new))
    with pytest.raises(ValueError, match=error):
        load_registry(tmp_path)


def test_platform_tables_are_left_to_the_new_loader(tmp_path):
    ground = '[platforms.airports]\nname = "METAR airports"\nlocation = "ground"\n'
    package(tmp_path, PACKAGE + ground)
    package(tmp_path, 'name = "Ground"\nagency = "NOAA"\n' + ground, "ground")
    assert list(load_registry(tmp_path)) == ["60133"]


def test_ambiguous_fleets_and_missing_tracks_are_rejected(tmp_path):
    package(tmp_path)
    package(tmp_path, PACKAGE.replace("Example", "Another"), "second")
    with pytest.raises(ValueError, match="duplicate NORAD"):
        load_registry(tmp_path)
    with pytest.raises(ValueError, match="Missing tracks"):
        apply_registry({"satellites": []}, load_registry())


def test_a_satellite_without_a_saved_track_is_skipped(tmp_path):
    new = '[satellites.37849]\nname = "Suomi NPP"\n'
    package(tmp_path, PACKAGE + new)
    doc = json.loads((SAMPLES / "orbits.json").read_bytes())
    assert "37849" not in {s["id"] for s in doc["satellites"]}
    members = apply_registry(doc, load_registry(tmp_path))["satellites"]
    assert [s["id"] for s in members] == ["60133"]


def test_registry_overrides_archived_metadata_without_moving_the_track(tmp_path):
    package(tmp_path)
    fleet = load_registry(tmp_path)
    doc = json.loads((SAMPLES / "orbits.json").read_bytes())
    track = next(s for s in doc["satellites"] if s["id"] == "60133")
    (updated,) = apply_registry(doc, fleet)["satellites"]
    assert updated["group"] == "Example"
    for key in ("positions", "elements", "epoch", "source_url"):
        assert updated[key] == track[key]
    track["elements"]["NORAD_CAT_ID"] = -1
    with pytest.raises(ValueError, match="disagree"):
        apply_registry(doc, fleet)


def test_a_disabled_group_is_neither_collected_nor_drawn(tmp_path):
    other = PACKAGE.replace("60133", "41836").replace("GOES-19", "H9")
    other = other.replace("Example", "Foreign").replace("Eastern", "Himawari-9")
    package(tmp_path)
    package(tmp_path, "enabled = false\n" + other, "foreign")
    assert list(load_registry(tmp_path)) == ["60133"]
    hidden = load_registry(tmp_path, enabled=False)
    assert list(hidden) == ["41836"]
    # A week saved before the switch still contains the track.
    repo = ic.Repository.create(ic.in_memory_storage())
    tracks = Atlas(repo, ingest(repo)).read("orbits")
    assert "41836" in tracks.satellite.values
    shown = {s["name"] for s in plots.earth(tracks).model["orbits"]["satellites"]}
    assert "GOES-19" in shown and "Himawari-9" not in shown


def test_disabled_packages_are_still_validated(tmp_path):
    package(tmp_path)
    package(tmp_path, "enabled = false\n" + PACKAGE.replace("boom", "bad"), "broken")
    with pytest.raises(ValueError, match="model.deck"):
        load_registry(tmp_path)


def test_enabled_must_be_boolean_and_something_must_remain(tmp_path):
    package(tmp_path, 'enabled = "no"\n' + PACKAGE)
    with pytest.raises(ValueError, match="enabled must be boolean"):
        load_registry(tmp_path)
    (tmp_path / "example/constellation.toml").write_text("enabled = false\n" + PACKAGE)
    with pytest.raises(ValueError, match="is disabled"):
        load_registry(tmp_path)


def test_only_us_operated_groups_are_enabled():
    groups = {s["group"] for s in load_registry().values()}
    assert groups.isdisjoint({"Himawari", "Meteosat", "Copernicus"})
    assert {s["group"] for s in load_registry(enabled=False).values()} == {
        "Himawari",
        "Meteosat",
        "Copernicus",
    }
