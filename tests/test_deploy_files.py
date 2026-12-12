"""The deployment files the docs refer to exist and keep secrets out of the image (#99)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_docker_image_excludes_local_secrets_and_state():
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    for entry in (".env", "config.json", ".venv/", "uploads/"):
        assert entry in ignored


def test_start_commands_run_one_worker_of_the_web_app():
    for name in ("Dockerfile", "Procfile"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "deepseek_wrapper.web:app" in text and "--workers" in text and "1" in text


def test_deployment_guide_only_uses_files_that_exist():
    guide = (ROOT / "docs" / "deployment.md").read_text(encoding="utf-8")
    for name in ("Dockerfile", "docker-compose.yml", "Procfile"):
        assert name in guide and (ROOT / name).exists()
