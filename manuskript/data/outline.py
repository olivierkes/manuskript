#!/usr/bin/env python
# --!-- coding: utf8 --!--
from __future__ import annotations

import os
from collections import OrderedDict
from enum import Enum, unique
from typing import Iterator, Optional

from manuskript.data.abstractData import AbstractData, DataStatus
from manuskript.data.goal import Goal
from manuskript.data.labels import LabelHost, Label
from manuskript.data.links import Links, LinkAction
from manuskript.data.plots import Plots
from manuskript.data.status import StatusHost, Status
from manuskript.data.template import Template, TemplateLevel
from manuskript.data.unique_id import UniqueIDHost, UniqueID
from manuskript.io.mmdFile import MmdFile
from manuskript.util import CounterKind, countText, safeInt, safeFilename, validBool, validInt, validVariantValue, validString
from manuskript.data import Characters, Character


@unique
class OutlineState(Enum):
    UNDEFINED = (0,)
    OPTIMIZED = (1,)
    COMPLETE = 2


class OutlineItem(AbstractData):
    def __init__(self, path: str, outline: Outline) -> None:
        AbstractData.__init__(self, path)
        self.file: MmdFile = MmdFile(self.dataPath)
        self.outline: Outline = outline
        self.state: OutlineState = OutlineState.UNDEFINED
        self.links: Links = Links()

        self.UID: Optional[UniqueID] = None
        self.title: str = ""
        self.type: str = ""
        self.summarySentence: Optional[str] = None
        self.summaryFull: Optional[str] = None
        self.POV: Optional[Character] = None
        self.notes: Optional[str] = None
        self.label: Optional[Label] = None
        self.status: Optional[Status] = None
        self.compile: bool = True
        self.goal: Optional[Goal] = None

    def changePath(self, path: str) -> None:
        AbstractData.changePath(self, path)
        self.file = MmdFile(self.dataPath)

    def parentItem(self) -> OutlineItem | None:
        for item in self.outline.all():
            if item.contains(self):
                return item

        return None

    def contains(self, item: OutlineItem) -> bool:
        return False

    @classmethod
    def loadMetadata(cls, item: OutlineItem, metadata: OrderedDict[str, str]) -> None:
        ID: Optional[str] = metadata.get("ID")
        if ID is None:
            return

        uid: int = validInt(ID)
        if (item.UID is None) or (hash(item.UID) != uid):
            item.UID = item.outline.host.loadID(uid)

        def loadCharacterByID(outline: Outline, characterID: str | None) -> Character | None:
            return outline.characters.getPOVByID(safeInt(characterID, -1))

        def loadLabelByID(outline: Outline, labelID: str | None) -> Label | None:
            return outline.labels.getLabelByID(safeInt(labelID, 0))

        def loadStatusByID(outline: Outline, statusID: str | None) -> Status | None:
            return outline.statuses.getStatusByID(safeInt(statusID, 0))

        item.title = validString(metadata.get("title", None))
        item.type = metadata.get("type", "md")
        item.summarySentence = metadata.get("summarySentence", None)
        item.summaryFull = metadata.get("summaryFull", None)
        item.POV = loadCharacterByID(item.outline, metadata.get("POV", None))
        item.notes = metadata.get("notes", None)
        item.label = loadLabelByID(item.outline, metadata.get("label", None))
        item.status = loadStatusByID(item.outline, metadata.get("status", None))
        item.compile = validBool(metadata.get("compile"))
        item.goal = Goal.parse(metadata.get("setGoal", None))

    @classmethod
    def saveMetadata(cls, item: OutlineItem) -> OrderedDict[str, str]:
        metadata = OrderedDict()

        if item.UID is None:
            return metadata

        metadata["title"] = item.title
        metadata["ID"] = str(item.UID)
        metadata["type"] = item.type
        metadata["summarySentence"] = item.summarySentence
        metadata["summaryFull"] = item.summaryFull
        metadata["POV"] = None if item.POV is None else str(item.POV.UID)
        metadata["notes"] = item.notes
        metadata["label"] = None if item.label is None else item.label.ID
        metadata["status"] = None if item.status is None else item.status.ID
        metadata["compile"] = item.compile
        metadata["setGoal"] = str(item.goal)

        return metadata

    def textCount(self, counterKind: CounterKind | None = None) -> int:
        return 0

    def goalKind(self) -> CounterKind:
        return CounterKind.WORDS if self.goal is None else self.goal.kind

    def goalCount(self) -> int:
        return validVariantValue(self.goal)

    def complete(self, statusCompletion: bool = True, optimized: bool = True) -> None:
        AbstractData.complete(self, statusCompletion)

        if self.dataStatus != DataStatus.LOADED:
            return

        self.state = OutlineState.OPTIMIZED if optimized else OutlineState.COMPLETE

    def load(self, optimized: bool = True) -> None:
        AbstractData.load(self)

    def save(self) -> None:
        AbstractData.save(self)

    def delete(self) -> None:
        AbstractData.delete(self)
        self._delete()

        parent: Optional[OutlineItem] = self.parentItem()
        if (parent is not None) and (type(parent) is OutlineFolder):
            parent.removeItem(self)

    def _reload(self) -> None:
        if self.UID is not None:
            self.links.call(LinkAction.RELOAD, self.UID, self)

    def _update(self) -> None:
        if self.UID is not None:
            self.links.call(LinkAction.UPDATE, self.UID, self)

    def _delete(self) -> None:
        if self.UID is not None:
            self.links.call(LinkAction.DELETE, self.UID, self)

    def forceUpdate(self) -> None:
        self._update()


class OutlineText(OutlineItem):
    text: str
    cache: dict

    def __init__(self, path: str, outline: Outline) -> None:
        OutlineItem.__init__(self, path, outline)

        self.text: str = ""
        self.cache: dict = dict()
        self.type: str = "md"

    def changePath(self, path: str) -> None:
        OutlineItem.changePath(self, path)
        OutlineItem._update(self)

    def textCount(self, counterKind: CounterKind | None = None) -> int:
        if counterKind is None:
            counterKind = self.goalKind()

        textHash = hash(self.text)
        if textHash not in self.cache:
            self.cache.clear()
            self.cache[textHash] = True

        if counterKind.name not in self.cache:
            self.cache[counterKind.name] = super().textCount(counterKind) + countText(
                self.text, counterKind
            )
        return self.cache[counterKind.name]

    def load(self, optimized: bool = True) -> None:
        OutlineItem.load(self)

        metadata, body = self.file.loadMMD(optimized)

        if (optimized) or (self.state != OutlineState.OPTIMIZED):
            OutlineItem.loadMetadata(self, metadata)

        if body is not None:
            self.text = body
            optimized = False

        OutlineItem._reload(self)
        self.complete(optimized=optimized)

    def save(self) -> None:
        if self.state == OutlineState.OPTIMIZED:
            if self.UID is not None:
                self.outline.host.removeID(self.UID)

            self.load(False)

        OutlineItem.save(self)

        metadata = OutlineItem.saveMetadata(self)
        self.file.save((metadata, self.text))
        self.complete()

    def delete(self) -> None:
        OutlineItem.delete(self)

        self.file.remove()
        self.complete()


class OutlineFolder(OutlineItem):
    items: list[OutlineItem]

    def __init__(self, path: str, outline: Outline) -> None:
        OutlineItem.__init__(self, os.path.join(path, "folder.txt"), outline)

        self.folderPath: str = path
        self.items: list[OutlineItem] = list()
        self.type: str = "folder"

    def changePath(self, path: str) -> None:
        OutlineItem.changePath(self, os.path.join(path, "folder.txt"))

        self.folderPath = path

        index = 0
        for item in self.items:
            filename = safeFilename(
                "%s-%s" % (str(index), item.title), None if type(item) is OutlineFolder else "md"
            )
            path_ = os.path.join(self.folderPath, filename)

            item.changePath(path_)
            index += 1

        OutlineItem._update(self)

    def addFolder(self, name: str) -> OutlineFolder:
        filename = safeFilename("%d-%s" % (len(self.items), name))

        item = OutlineFolder(os.path.join(self.folderPath, filename), self.outline)
        item.UID = self.outline.host.newID()
        item.title = name

        self.items.append(item)
        OutlineItem._update(self)
        return item

    def addText(self, name: str) -> OutlineText:
        filename = safeFilename("%d-%s" % (len(self.items), name), "md")

        item = OutlineText(os.path.join(self.folderPath, filename), self.outline)
        item.UID = self.outline.host.newID()
        item.title = name

        self.items.append(item)
        OutlineItem._update(self)
        return item

    def removeItem(self, item: OutlineItem) -> None:
        if item.UID is None:
            return

        ID: int = hash(item.UID)
        self.items.remove(item)

        if item.dataStatus != DataStatus.DELETING:
            item.delete()

        if type(item) is OutlineFolder:
            OutlineFolder.deleteItems(item)

        OutlineItem._update(self)

    def initTemplate(self, levels: list, goal: Goal) -> None:
        level = levels[0]

        for i in range(level.size):
            name = "%s %d" % (level.name, i + 1)

            if len(levels) > 1:
                item = self.addFolder(name)
                item.initTemplate(levels[1:], goal)
                item.goal = Goal(item.goalCount())
            else:
                item = self.addText(name)
                item.goal = goal

    def __iter__(self) -> Iterator[OutlineItem]:
        return self.items.__iter__()

    def contains(self, item: OutlineItem) -> bool:
        return item in self.items

    @classmethod
    def loadItems(cls, outline: Outline, folder: OutlineFolder, recursive: bool = True) -> None:
        folder.items.clear()

        names = os.listdir(folder.folderPath)
        names.remove("folder.txt")
        names.sort()

        for name in names:
            path = os.path.join(folder.folderPath, name)

            if os.path.isdir(path):
                item = OutlineFolder(path, outline)
            else:
                item = OutlineText(path, outline)

            try:
                item.load()
            except FileNotFoundError:
                continue

            folder.items.append(item)

        if recursive:
            for item in filter(
                lambda outlineItem: type(outlineItem) is OutlineFolder, folder.items
            ):
                if type(item) is OutlineFolder:
                    cls.loadItems(outline, item, recursive)

    def textCount(self, counterKind: CounterKind | None = None) -> int:
        if counterKind is None:
            counterKind = self.goalKind()

        count = super().textCount(counterKind)
        count += sum(item.textCount(counterKind) for item in self.items)
        return count

    def goalCount(self) -> int:
        count = super().goalCount()

        if self.goal is None:
            count += sum(item.goalCount() for item in self.items)

        return count

    def load(self, optimized: bool = True) -> None:
        OutlineItem.load(self)

        metadata, _ = self.file.loadMMD(True)
        OutlineItem.loadMetadata(self, metadata)

        if not optimized:
            optimized = any(item.state != OutlineState.COMPLETE for item in self.items)

        OutlineItem._reload(self)
        self.complete(optimized=optimized)

    @classmethod
    def saveItems(cls, folder: OutlineFolder, recursive: bool = True) -> None:
        for item in folder.items:
            item.save()

        if recursive:
            for item in filter(
                lambda outlineItem: type(outlineItem) is OutlineFolder, folder.items
            ):
                if type(item) is OutlineFolder:
                    cls.saveItems(item, recursive)

    def save(self) -> None:
        self.type = "folder"

        OutlineItem.save(self)
        os.makedirs(self.folderPath, exist_ok=True)

        metadata = OutlineItem.saveMetadata(self)
        self.file.save((metadata, "\n"))
        self.complete()

    @classmethod
    def deleteItems(cls, folder: OutlineFolder, recursive: bool = True) -> None:
        for item in folder.items:
            item.delete()

        if recursive:
            for item in filter(
                lambda outlineItem: type(outlineItem) is OutlineFolder, folder.items
            ):
                if type(item) is OutlineFolder:
                    cls.deleteItems(item, recursive)

    def delete(self) -> None:
        self.type = "folder"

        OutlineItem.delete(self)

        self.file.remove()
        self.complete()


class Outline(AbstractData):
    def __init__(
        self,
        path: str,
        characters: Characters,
        plots: Plots,
        labels: LabelHost,
        statuses: StatusHost,
    ) -> None:
        AbstractData.__init__(self, os.path.join(path, "outline"))
        self.host: UniqueIDHost = UniqueIDHost()
        self.characters: Characters = characters
        self.plots: Plots = plots
        self.labels: LabelHost = labels
        self.statuses: StatusHost = statuses
        self.items: list[OutlineItem] = list()
        self.cache: dict = dict()

    def changePath(self, path: str) -> None:
        AbstractData.changePath(self, os.path.join(path, "outline"))

        index = 0
        for item in self.items:
            filename = safeFilename(
                "%s-%s" % (str(index), item.title), None if type(item) is OutlineFolder else "md"
            )
            path_ = os.path.join(self.dataPath, filename)

            item.changePath(path_)
            index += 1

    def addFolder(self, name: str) -> OutlineFolder:
        filename = safeFilename("%d-%s" % (len(self.items), name))

        item = OutlineFolder(os.path.join(self.dataPath, filename), self)
        item.UID = self.host.newID()
        item.title = name

        self.items.append(item)
        return item

    def addText(self, name: str) -> OutlineText:
        filename = safeFilename("%d-%s" % (len(self.items), name), "md")

        item = OutlineText(os.path.join(self.dataPath, filename), self)
        item.UID = self.host.newID()
        item.title = name

        self.items.append(item)
        return item

    def removeItem(self, item: OutlineItem) -> None:
        if item.UID is None:
            return

        ID: int = hash(item.UID)
        self.items.remove(item)

        if ID in self.cache:
            self.cache.pop(ID)

        item.delete()
        if type(item) is OutlineFolder:
            OutlineFolder.deleteItems(item)

    def initTemplate(self, template: Template) -> None:
        if len(template.levels) == 0:
            return

        level = template.levels[0]

        for i in range(level.size):
            name = "%s %d" % (level.name, i + 1)

            if len(template.levels) > 1:
                folder: OutlineFolder = self.addFolder(name)
                folder_goal: Goal = Goal(folder.goalCount())
                folder.initTemplate(template.levels[1:], folder_goal if template.goal is None else template.goal)
                folder.goal = folder_goal
            else:
                item: OutlineText = self.addText(name)
                item.goal = template.goal

    def __iter__(self) -> Iterator[OutlineItem]:
        return self.items.__iter__()

    def getItemByID(self, ID: int) -> OutlineItem | None:
        if ID in self.cache:
            return self.cache.get(ID)

        for item in self.all():
            if hash(item.UID) == ID:
                return item

        return None

    def all(self) -> list[OutlineItem]:
        result: list[OutlineItem] = []
        queue: list[OutlineItem] = list(self.items)

        while len(queue) > 0:
            item = queue.pop()
            self.cache[hash(item.UID)] = item

            if type(item) is OutlineFolder:
                for child in item:
                    queue.append(child)

            result.append(item)

        return result

    def textCount(self, counterKind: CounterKind | None = None) -> int:
        if counterKind is None:
            counterKind = self.goalKind()

        return sum(item.textCount(counterKind) for item in self.items)

    def goalKind(self) -> CounterKind:
        if len(self.items) > 0:
            return self.items[0].goalKind()

        return CounterKind.WORDS

    def goalCount(self) -> int:
        return sum(item.goalCount() for item in self.items)

    def load(self) -> None:
        self.items.clear()
        self.cache.clear()

        AbstractData.load(self)

        if not os.path.isdir(self.dataPath):
            self.complete(False)
            return

        names = os.listdir(self.dataPath)
        names.sort()

        for name in names:
            path = os.path.join(self.dataPath, name)

            if os.path.isdir(path):
                item = OutlineFolder(path, self)
            else:
                item = OutlineText(path, self)

            try:
                item.load()
            except FileNotFoundError:
                continue

            self.items.append(item)

        for item in filter(lambda outlineItem: type(outlineItem) is OutlineFolder, self.items):
            if type(item) is OutlineFolder:
                OutlineFolder.loadItems(self, item, True)

        self.complete()

    def save(self) -> None:
        AbstractData.save(self)

        if not self.items:
            self.complete()
            return

        os.makedirs(self.dataPath, exist_ok=True)
        for item in self.items:
            item.save()

        for item in filter(lambda outlineItem: type(outlineItem) is OutlineFolder, self.items):
            if type(item) is OutlineFolder:
                OutlineFolder.saveItems(item, True)

        self.complete()
