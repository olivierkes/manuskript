#!/usr/bin/env python
# --!-- coding: utf8 --!--

import pytest
from lxml import etree as ET
from PyQt5.QtCore import QPersistentModelIndex, Qt
from PyQt5.QtGui import QStandardItem

from manuskript.enums import Plot, PlotStep
from manuskript.load_save.version_1 import addPlotItem


@pytest.mark.parametrize("column", [PlotStep.name, PlotStep.meta])
def test_move_resolution_step_keeps_columns_and_saved_fields(MWEmptyProject, column):
    model = MWEmptyProject.mdlPlots
    plot, _ = model.addPlot("Two doors")
    steps = model.index(plot.row(), Plot.steps)
    rows = [("Key", "3", "copper", "Find the key"),
            ("Door", "8", "blue", "Open the door")]
    for row in rows:
        model.itemFromIndex(steps).appendRow([QStandardItem(text) for text in row])

    view = MWEmptyProject.lstSubPlots
    view.setRootIndex(steps)
    view.selectRow(1)
    data = model.mimeData(view.selectionModel().selectedIndexes())
    source = QPersistentModelIndex(model.index(1, PlotStep.name, steps))
    assert model.dropMimeData(data, Qt.MoveAction, 0, column, steps)
    # The view removes the original row after a successful internal move.
    assert model.removeRow(source.row(), steps)

    assert model.columnCount(steps) == len(PlotStep)
    saved = addPlotItem(ET.Element("plots"), model)[plot.row()]
    assert [tuple(step.get(field.name) for field in PlotStep) for step in saved] == rows[::-1]
