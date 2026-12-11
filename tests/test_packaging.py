"""setup.py must ship the web UI's templates and static files as package data."""
import ast
import fnmatch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "deepseek_wrapper"


def _setup_kwargs():
    tree = ast.parse((ROOT / "setup.py").read_text(encoding="utf-8"))
    call = next(node for node in ast.walk(tree)
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "setup")
    return {kw.arg: kw.value for kw in call.keywords}


def test_web_ui_files_are_declared_as_package_data():
    kwargs = _setup_kwargs()
    package_data = ast.literal_eval(kwargs["package_data"])
    patterns = package_data["deepseek_wrapper"]
    for folder in ("templates", "static"):
        files = [p for p in (PACKAGE / folder).iterdir() if p.is_file()]
        assert files, folder
        for path in files:
            rel = path.relative_to(PACKAGE).as_posix()
            assert any(fnmatch.fnmatch(rel, pattern) for pattern in patterns), rel


def test_data_folders_are_not_left_to_namespace_discovery():
    # include_package_data=True made setuptools treat templates/ and static/
    # as implicit namespace packages, which it warns it will stop shipping.
    assert "include_package_data" not in _setup_kwargs()
