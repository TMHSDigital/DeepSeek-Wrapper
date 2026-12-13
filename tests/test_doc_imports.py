"""Every `from deepseek_wrapper... import ...` line in the docs must work."""
import glob
import importlib
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMPORT = re.compile(r"^\s*from (deepseek_wrapper(?:\.\w+)*) import ([\w, ]+)$", re.MULTILINE)


def _doc_imports():
    files = [os.path.join(ROOT, "README.md")] + sorted(glob.glob(os.path.join(ROOT, "docs", "*.md")))
    found = set()
    for path in files:
        with open(path, encoding="utf-8") as f:
            for module, names in IMPORT.findall(f.read()):
                for name in names.split(","):
                    if name.strip():
                        found.add((os.path.basename(path), module, name.strip()))
    return sorted(found)


@pytest.mark.parametrize("doc,module,name", _doc_imports())
def test_documented_imports_work(doc, module, name):
    assert hasattr(importlib.import_module(module), name), f"{doc}: from {module} import {name}"


def test_error_classes_are_exported():
    import deepseek_wrapper
    from deepseek_wrapper.errors import DeepSeekAPIError, DeepSeekAuthError

    assert deepseek_wrapper.DeepSeekAPIError is DeepSeekAPIError
    assert deepseek_wrapper.DeepSeekAuthError is DeepSeekAuthError
    assert {"DeepSeekAPIError", "DeepSeekAuthError"} <= set(deepseek_wrapper.__all__)
