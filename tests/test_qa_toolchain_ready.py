"""Verification tests confirming the developer QA toolchain is installed and excluded from Nemov.spec."""

import importlib
import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from hypothesis import given, settings, strategies as st
from PyQt6.QtWidgets import QPushButton

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestQaToolchainReady(unittest.TestCase):
    def test_01_required_qa_packages_import_cleanly(self):
        for pkg in ("pytest", "pytestqt", "hypothesis", "pywinauto", "PyQt6.QtTest", "PIL.Image"):
            mod = importlib.import_module(pkg)
            self.assertIsNotNone(mod, f"Failed to import {pkg}")

    def test_02_nemov_spec_excludes_tests_and_qa_tools(self):
        spec_text = (ROOT_DIR / "Nemov.spec").read_text(encoding="utf-8")
        for excluded in ("'tests'", "'pytest'", "'pytestqt'", "'hypothesis'", "'pywinauto'"):
            self.assertIn(excluded, spec_text, f"{excluded} must remain excluded from Nemov.spec")

    @given(txt=st.text(max_size=40))
    @settings(max_examples=25, deadline=None)
    def test_03_hypothesis_property_strategy_handles_varied_unicode(self, txt: str):
        cleaned = txt.strip()
        self.assertIsInstance(cleaned, str)


def test_04_pytest_qt_qtbot_button_click_offscreen(qtbot):
    clicked = []
    btn = QPushButton("تست کلیک")
    qtbot.addWidget(btn)
    btn.clicked.connect(lambda: clicked.append(True))
    btn.show()
    from PyQt6.QtCore import Qt

    qtbot.mouseClick(btn, Qt.MouseButton.LeftButton)
    assert clicked == [True]
