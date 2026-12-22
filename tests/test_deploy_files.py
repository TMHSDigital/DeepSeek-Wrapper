"""The deployment files the docs refer to exist and keep secrets out of the image (#99)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_docker_image_excludes_local_secrets_and_state():
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    for entry in ("**/.env", "**/config.json", ".venv/", "**/uploads/", "**/conversations/", "**/saved_chats/"):
        assert entry in ignored


def test_start_commands_run_one_worker_of_the_web_app():
    for name in ("Dockerfile", "Procfile"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "deepseek_wrapper.web:app" in text and "--workers" in text and "1" in text


def test_deployment_guide_only_uses_files_that_exist():
    guide = (ROOT / "docs" / "deployment.md").read_text(encoding="utf-8")
    for name in ("Dockerfile", "docker-compose.yml", "Procfile"):
        assert name in guide and (ROOT / name).exists()


def test_dependency_minimums_include_the_security_fixes():
    import re
    setup = (ROOT / "setup.py").read_text(encoding="utf-8")
    floors = dict(re.findall(r'"([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?>=([0-9.]+)"', setup))

    def at_least(name, version):
        have = tuple(int(x) for x in floors[name].split("."))
        return have >= tuple(int(x) for x in version.split("."))

    assert at_least("python-multipart", "0.0.31")
    assert at_least("starlette", "1.3.1")
    assert at_least("markdown", "3.8.1")
    assert at_least("requests", "2.33.0")
