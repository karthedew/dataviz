"""Studio views are found from the notebook's header, without running it."""

import pytest

from constellation_insights.config.application import load_app
from constellation_insights.config.views import RESERVED, Views, studio_views

HEADER = """# /// script
# requires-python = ">=3.14"
#
# [tool.marimo-studio]
# {settings}
# ///

raise AssertionError("must not execute")
"""


@pytest.fixture
def notebook(tmp_path):
    for name in ("briefing", "observations", "models"):
        (tmp_path / "views" / name).mkdir(parents=True)
        (tmp_path / "views" / name / "view.toml").touch()
    (tmp_path / "views/draft").mkdir()
    (tmp_path / "views/.locks").mkdir()
    return tmp_path / "notebook.py"


def write(notebook, settings):
    notebook.write_text(HEADER.format(settings="\n# ".join(settings)))


def test_the_default_view_comes_first(notebook):
    write(notebook, ['default = "observations"', 'view_root = "views"'])
    names = ("observations", "briefing", "models")
    assert studio_views(notebook) == Views(names, "observations")


def test_studio_uses_its_own_folder_without_a_view_root(notebook):
    view = notebook.parent / "studio/notebook/main"
    view.mkdir(parents=True)
    (view / "view.toml").touch()
    write(notebook, ['default = "main"'])
    assert studio_views(notebook) == Views(("main",), "main")


def test_a_notebook_without_studio_settings_is_an_ordinary_one(notebook):
    for text in ("", "import marimo\n", "# /// script\n# dependencies = []\n# ///\n"):
        notebook.write_text(text)
        assert studio_views(notebook) is None


@pytest.mark.parametrize(
    "settings,problem",
    [
        (
            ['default = "x"', 'view_root = "views"'],
            "Studio default 'x' has no views/x/view.toml",
        ),
        (
            ['default = "draft"', 'view_root = "views"'],
            "Studio default 'draft' has no views/draft/view.toml",
        ),
        (['view_root = "views"'], '[tool.marimo-studio] needs default = "<view>"'),
        (["default ="], "the script header: "),
    ],
)
def test_the_application_names_the_page_and_notebook(notebook, settings, problem):
    write(notebook, settings)
    (found,) = problems(notebook)
    assert found.startswith(problem)


def problems(notebook):
    """What the application reports for this notebook, without the common prefix."""
    config = notebook.with_name("app.toml")
    config.write_text(
        '[app]\ntitle = "A"\n[[app.pages]]\nid = "lightning"\ntitle = "L"\n'
        'notebook = "notebook.py"\n'
    )
    with pytest.raises(ValueError) as error:
        load_app(config)
    prefix = f"{config}: lightning: {notebook}: "
    lines = str(error.value).splitlines()
    assert all(line.startswith(prefix) for line in lines)
    return [line.removeprefix(prefix) for line in lines]


def test_every_view_that_studio_refuses_is_listed(notebook, tmp_path_factory):
    write(notebook, ['default = "observations"', 'view_root = "views"'])
    views = notebook.parent / "views"
    outside = tmp_path_factory.mktemp("outside")
    (outside / "view.toml").touch()
    for name in ("my_view", "health", ".old", ".marimo-studio-stage-0"):
        (views / name).mkdir()
        (views / name / "view.toml").touch()
    (views / "linked").symlink_to(outside)
    (views / "models/view.toml").unlink()
    (views / "models/view.toml").symlink_to(outside / "view.toml")
    name = "a view name must be lowercase letters, digits and -"
    assert problems(notebook) == [
        f"views/.old: {name}",
        "views/health: Studio reserves the view name 'health'",
        "views/linked is a symlink, which Studio refuses",
        "views/models/view.toml is a symlink, which Studio refuses",
        f"views/my_view: {name}",
    ]


def test_the_default_view_may_not_be_a_link(notebook, tmp_path_factory):
    write(notebook, ['default = "x"', 'view_root = "views"'])
    outside = tmp_path_factory.mktemp("outside")
    (outside / "view.toml").touch()
    (notebook.parent / "views/x").symlink_to(outside)
    assert problems(notebook) == ["views/x is a symlink, which Studio refuses"]


@pytest.mark.parametrize("root", ['"../outside"', '"/tmp"', '"views/.."', '""', "3"])
def test_the_view_root_is_a_folder_beside_the_notebook(notebook, root):
    write(notebook, ['default = "observations"', f"view_root = {root}"])
    (found,) = problems(notebook)
    assert found.startswith("[tool.marimo-studio] view_root must be a folder beside")


def test_the_view_root_may_not_be_a_link(notebook):
    write(notebook, ['default = "observations"', 'view_root = "linked/views"'])
    (notebook.parent / "linked").symlink_to(notebook.parent)
    assert problems(notebook) == ["linked is a symlink, which Studio refuses"]


@pytest.mark.parametrize(
    "header,problem",
    [
        ("tool = 3", "the script header: tool must be a table"),
        ("tool.marimo-studio = 3", "[tool.marimo-studio] must be a table"),
        ("tool.marimo-studio.default = 3", "[tool.marimo-studio] needs default"),
    ],
)
def test_a_header_with_wrong_types_is_a_problem_of_its_notebook(
    notebook, header, problem
):
    notebook.write_text(f"# /// script\n# {header}\n# ///\n")
    (found,) = problems(notebook)
    assert found.startswith(problem)


def test_the_reserved_names_are_those_of_studio():
    from marimo_studio._workspace.models import RESERVED_VIEW_NAMES

    assert RESERVED == RESERVED_VIEW_NAMES
