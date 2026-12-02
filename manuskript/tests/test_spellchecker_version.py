#!/usr/bin/env python
# --!-- coding: utf8 --!--

"""Tests for the detection of the spellchecker libraries"""

import types

import pytest

from manuskript.functions import spellchecker as S


def test_versionTuple():
    assert S.versionTuple("6.7.7") == (6, 7, 7)
    assert S.versionTuple("6.3.8rc1") == (6, 3, 8)
    assert S.versionTuple("") == ()
    assert S.versionTuple(None) == ()

    # compared as numbers, not as text
    assert S.versionTuple("6.10.2") > S.versionTuple("6.3.8")
    assert S.versionTuple("6.3.7") < S.versionTuple("6.3.8")


def test_installedVersion_falls_back_to_the_module_attribute():
    module = types.ModuleType("not_an_installed_distribution")
    assert S.installedVersion(module, "not-an-installed-distribution") is None

    module.__version__ = "1.2.3"
    assert S.installedVersion(module, "not-an-installed-distribution") == "1.2.3"


def test_symspellpy_is_detected():
    # Recent symspellpy releases have no __version__ attribute, and Python 3.12
    # has no distutils: neither must hide an installed symspellpy.
    symspellpy = pytest.importorskip("symspellpy")

    assert S.symspellpy is symspellpy
    assert S.SymSpellDictionary.isInstalled()
