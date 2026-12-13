#!/usr/bin/env python
# --!-- coding: utf8 --!--

"""Tests for the Bulk Info Manager in the Characters tab."""

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QStandardItem
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QMessageBox, qApp


def test_bulkCharacterSelection(MWEmptyProject, monkeypatch, request):
    MW = MWEmptyProject
    MW.lstTabs.setCurrentRow(MW.TabPersos)
    tree = MW.lstCharacters
    characters = [MW.mdlCharacter.addCharacter(name=name) for name in ("Alex", "Bea", "Cal")]
    first, middle, last = [tree.getItemByID(c.ID()) for c in characters]

    if not MW.isVisible():
        MW.show()
        request.addfinalizer(MW.hide)
    qApp.processEvents()

    def click(item, modifier=Qt.NoModifier):
        tree.scrollToItem(item)
        pos = tree.visualItemRect(item).center()
        QTest.mouseClick(tree.viewport(), Qt.LeftButton, modifier, pos)

    click(first)
    click(last, Qt.ControlModifier)
    assert MW.BulkManageUi.lblCharactersDynamic.text() == '"Alex", "Cal"'

    click(middle, Qt.ControlModifier)
    assert set(MW.bulkAffectedCharacters) == {"Alex", "Bea", "Cal"}
    click(middle, Qt.ControlModifier)
    click(first.parent(), Qt.ControlModifier)
    assert MW.BulkManageUi.lblCharactersDynamic.text() == '"Alex", "Cal"'

    MW.lstTabs.setCurrentRow(MW.TabPlots)
    MW.lstTabs.setCurrentRow(MW.TabPersos)
    bulk = MW.BulkManageUi
    bulk.tableView.model().appendRow([QStandardItem("City"), QStandardItem("Paris")])
    monkeypatch.setattr(QMessageBox, "information", lambda *args: QMessageBox.Ok)
    bulk.btnPersoBulkApply.click()
    assert [[info.value for info in c.infos] for c in characters] == [["Paris"], [], ["Paris"]]

    for start, end in ((first, last), (last, first)):
        click(start)
        assert MW.BulkManageUi is None
        click(end, Qt.ShiftModifier)
        assert set(MW.bulkAffectedCharacters) == {"Alex", "Bea", "Cal"}

    click(middle)
    assert MW.BulkManageUi is None
    assert tree.currentCharacterID() == characters[1].ID()
