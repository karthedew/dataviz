"""Project lookup follows declarations, not the depth of an installed module."""

from constellation_insights import _paths


def test_nested_project_and_explicit_configuration(monkeypatch, tmp_path):
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_CONFIG", raising=False)
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_DEV_CONFIG", raising=False)
    project = tmp_path / "project"
    notebook = project / "notebooks" / "study"
    notebook.mkdir(parents=True)
    (project / "constellation-insights.toml").write_text('[app]\ntitle = "Local"\n')
    monkeypatch.chdir(notebook)
    assert _paths.project_root() == project

    other = tmp_path / "other"
    other.mkdir()
    config = other / "reviewed.toml"
    config.write_text('[app]\ntitle = "Other"\n')
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_DEV_CONFIG", str(config))
    assert _paths.project_root() == other
    monkeypatch.setenv(
        "CONSTELLATION_INSIGHTS_CONFIG", str(project / "constellation-insights.toml")
    )
    assert _paths.project_root() == project


def test_installed_package_never_uses_site_packages_as_project(monkeypatch, tmp_path):
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_CONFIG", raising=False)
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_DEV_CONFIG", raising=False)
    package = tmp_path / "site-packages" / "constellation_insights"
    package.mkdir(parents=True)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setattr(_paths, "PACKAGE", package)
    monkeypatch.chdir(workspace)
    assert _paths.project_root() == workspace
