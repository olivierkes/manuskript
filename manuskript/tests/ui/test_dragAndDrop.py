#!/usr/bin/env python
# --!-- coding: utf8 --!--

"""Tests for moving items in the tree of the editor by drag and drop."""

import pytest
from PyQt5.QtCore import Qt, QItemSelectionModel

from manuskript.enums import Outline
from manuskript.models import outlineItem


@pytest.fixture
def MWChapters(MWEmptyProject):
    """Returns the MainWindow, with a project of 4 folders with 4 texts each."""
    MW = MWEmptyProject
    MW.mainEditor.closeAllTabs()
    model = MW.mdlOutline
    model.removeRows(0, model.rowCount())

    for f in range(4):
        folder = outlineItem(title="Folder {}".format(f), parent=model.rootItem)
        for t in range(4):
            outlineItem(title="Text {}.{}".format(f, t), _type="md", parent=folder)

    return MW


def titles(folder):
    return [i.title() for i in folder.children()]


def dragAndDrop(tree, items, row, folder):
    """Moves `items` to `row` of `folder`, with the same steps as Qt.

    The drag starts on the last item. If it was selected already, this only
    changes the current item, not the selection."""
    model = tree.model()
    selection = tree.selectionModel()

    tree.setCurrentIndex(items[0].index())
    for item in items:
        selection.select(item.index(), QItemSelectionModel.Select | QItemSelectionModel.Rows)
    selection.setCurrentIndex(items[-1].index(), QItemSelectionModel.NoUpdate)

    data = model.mimeData([i for i in tree.selectedIndexes() if i.column() == 0])
    assert model.dropMimeData(data, Qt.MoveAction, row, 0, folder.index())

    # See QAbstractItemViewPrivate::clearOrRemove()
    for r in list(selection.selection()):
        model.removeRows(r.top(), r.bottom() - r.top() + 1, r.parent())


@pytest.mark.parametrize("folderRow", range(4))
@pytest.mark.parametrize("fromRow, toRow", [(1, 0), (2, 0), (2, 1), (3, 0), (3, 1), (3, 2),
                                            (0, 2), (0, 4), (1, 3), (2, 4)])
def test_moveText(MWChapters, folderRow, fromRow, toRow):
    """The other texts have to stay. They got lost if a text was dragged up in a
    folder that has the same row as the text (#719)."""
    folder = MWChapters.mdlOutline.rootItem.child(folderRow)

    expected = titles(folder)
    expected.insert(toRow, "Moved")
    expected.remove("Text {}.{}".format(folderRow, fromRow))
    expected = [t.replace("Moved", "Text {}.{}".format(folderRow, fromRow)) for t in expected]

    dragAndDrop(MWChapters.treeRedacOutline, [folder.child(fromRow)], toRow, folder)

    assert titles(folder) == expected


def test_moveTextWithFolderInOtherTab(MWChapters):
    """The same happened in every row, if the folder was open in another tab."""
    folder = MWChapters.mdlOutline.rootItem.child(0)
    MWChapters.mainEditor.setCurrentModelIndex(folder.index(), newTab=True)
    MWChapters.mainEditor.setCurrentModelIndex(folder.child(3).index(), newTab=True)

    dragAndDrop(MWChapters.treeRedacOutline, [folder.child(3)], 1, folder)

    assert titles(folder) == ["Text 0.0", "Text 0.3", "Text 0.1", "Text 0.2"]


@pytest.mark.parametrize("rows", [(2, 3), (3, 2)])
def test_moveTwoTexts(MWChapters, rows):
    """All the dragged texts are moved, not only the current one."""
    folder = MWChapters.mdlOutline.rootItem.child(3)

    dragAndDrop(MWChapters.treeRedacOutline, [folder.child(r) for r in rows], 0, folder)

    assert sorted(titles(folder)[:2]) == ["Text 3.2", "Text 3.3"]
    assert titles(folder)[2:] == ["Text 3.0", "Text 3.1"]


def test_treeSelectsEditedText(MWChapters):
    """After a text was added above the edited one, the tree still selects the edited one."""
    tree = MWChapters.treeRedacOutline
    folder = MWChapters.mdlOutline.rootItem.child(1)
    text = folder.child(1)

    tree.setCurrentIndex(text.index())
    tree.model().insertItem(outlineItem(title="New", _type="md"), 0, folder.index())
    text.setData(Outline.text, "Some more words")

    assert [i.internalPointer().title() for i in tree.selectedIndexes() if i.column() == 0] == ["Text 1.1"]
