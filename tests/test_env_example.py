"""`.env.example` lists every setting the code reads and holds no usable secret."""
import os
import re

from dotenv import dotenv_values

from deepseek_wrapper.config_manager import ENV_VARS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src", "deepseek_wrapper")
EXAMPLE = os.path.join(ROOT, ".env.example")
READ = re.compile(r"""(?:getenv|environ\.get|environ\[)\(?\s*["']([A-Z][A-Z0-9_]+)["']""")


def _settings_read_in_code():
    names = {name for names in ENV_VARS.values() for name in names}
    names.discard("DEEPSEEK_API_BASE_URL")  # legacy alias of DEEPSEEK_BASE_URL
    for folder, _, files in os.walk(SRC):
        for name in files:
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    names.update(READ.findall(f.read()))
    return names


def test_every_setting_read_in_code_is_in_the_example():
    with open(EXAMPLE, encoding="utf-8") as f:
        example = f.read()
    missing = sorted(n for n in _settings_read_in_code() if not re.search(rf"^#?\s*{n}=", example, re.M))
    assert missing == []


def test_the_example_sets_no_session_secret():
    assert not dotenv_values(EXAMPLE).get("SESSION_SECRET_KEY")


def test_an_unedited_copy_registers_only_the_built_in_tools():
    from deepseek_wrapper.web import TOOL_SETTINGS
    values = dotenv_values(EXAMPLE)
    for tool, (_, required) in TOOL_SETTINGS.items():
        assert not all(values.get(name) for name in required), tool
