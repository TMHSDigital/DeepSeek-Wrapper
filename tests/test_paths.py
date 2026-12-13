"""Where the web UI keeps uploads and the .env file it writes (#40)."""
import os


def test_uploads_default_to_the_working_directory(web_app, tmp_path, monkeypatch):
    monkeypatch.delenv("UPLOAD_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    assert web_app.upload_dir() == os.path.join(str(tmp_path), "uploads")


def test_upload_dir_can_be_set(web_app, tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "files"))
    assert web_app.upload_dir() == str(tmp_path / "files")


def test_env_file_is_the_one_in_the_working_directory(web_app, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert web_app.env_file_path() == os.path.join(str(tmp_path), ".env")


def test_env_file_is_found_in_a_parent_directory(web_app, tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("X=1\n")
    child = tmp_path / "sub"
    child.mkdir()
    monkeypatch.chdir(child)
    assert os.path.samefile(web_app.env_file_path(), tmp_path / ".env")

