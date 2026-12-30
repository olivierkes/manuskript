#!/usr/bin/env python
# --!-- coding: utf8 --!--

# Version 1 of file saving format.
# Aims at providing a plain-text way of saving a project
# (except for some elements), allowing collaborative work
# versioning and third-party editing.

import os
import re
import shutil
import string
import zipfile
from collections import OrderedDict

from PyQt5.QtCore import Qt, QModelIndex
from PyQt5.QtGui import QColor, QStandardItem
from PyQt5.QtWidgets import QListWidgetItem

from manuskript import settings
from manuskript.enums import Character, World, Plot, PlotStep, Outline
from manuskript.enums import SavingProgress
from manuskript.functions import mainWindow, iconColor, iconFromColorString
from manuskript.functions import statusMessage #Needed for testing.
from manuskript.converters import HTML2PlainText
from lxml import etree as ET

from manuskript.load_save.version_0 import loadFilesFromZip
from manuskript.models.characterModel import CharacterInfo
from manuskript.models import outlineItem
from manuskript.ui.listDialog import ListDialog

import logging
LOGGER = logging.getLogger(__name__)
_parser = ET.XMLParser(huge_tree=True)

try:
    import zlib  # Used with zipfile for compression

    compression = zipfile.ZIP_DEFLATED
except:
    compression = zipfile.ZIP_STORED

import io
import errno #For more precise error-handling.

cache = {}


characterMap = OrderedDict([
    (Character.name, "Name"),
    (Character.ID,   "ID"),
    (Character.importance, "Importance"),
    (Character.pov, "POV"),
    (Character.motivation, "Motivation"),
    (Character.goal, "Goal"),
    (Character.conflict, "Conflict"),
    (Character.epiphany, "Epiphany"),
    (Character.summarySentence, "Phrase Summary"),
    (Character.summaryPara, "Paragraph Summary"),
    (Character.summaryFull, "Full Summary"),
    (Character.notes, "Notes")
])


cstTmpFileSuf = ".tmp"
cstSavingProgressFileName = ".savingProgress.txt"

def formatMetaData(name, value, tabLength=10):

    # Multiline formatting
    if len(value.split("\n")) > 1:
        value = "\n".join([" " * (tabLength + 1) + l for l in value.split("\n")])[tabLength + 1:]

    # Avoid empty description (don't know how much MMD loves that)
    if name == "":
        name = "None"

    # Escapes ":" in name
    name = name.replace(":", "_.._")

    return "{name}:{spaces}{value}\n".format(
        name=name,
        spaces=" " * (tabLength - len(name)),
        value=value
    )


def slugify(name):
    """
    A basic slug function, that escapes all spaces to "_" and all non letters/digits to "-".
    @param name: name to slugify (str)
    @return: str
    """
    valid = string.ascii_letters + string.digits
    newName = ""
    for c in name:
        if c in valid:
            newName += c
        elif c in string.whitespace:
            newName += "_"
        else:
            newName += "-"
    return newName


def prepareToSave():
    # List of files to be written
    files = []
    # List of files to be removed
    removes = []
    # List of files to be moved
    moves = []
    
    # MainWindow interaction things.
    mw = mainWindow()
    
    # File format version
    files.append(("MANUSKRIPT", "1"))
    
    # General infos (book and author)
    # Saved in plain text, in infos.txt
    
    path = "infos.txt"
    content = ""
    for name, col in [
            ("Title", 0),
            ("Subtitle", 1),
            ("Serie", 2),
            ("Volume", 3),
            ("Genre", 4),
            ("License", 5),
            ("Author", 6),
            ("Email", 7),
            ]:
        item = mw.mdlFlatData.item(0, col)
        if item:
            val = item.text().strip()
        else:
            val = ""
            
        if val:
            content += "{name}:{spaces}{value}\n".format(
                name=name,
                spaces=" " * (15 - len(name)),
                value=val
            )
    files.append((path, content))
    
    ####################################################################################################################
    # Summary
    # In plain text, in summary.txt
    
    path = "summary.txt"
    content = ""
    for name, col in [
            ("Situation", 0),
            ("Sentence", 1),
            ("Paragraph", 2),
            ("Page", 3),
            ("Full", 4),
            ]:
        item = mw.mdlFlatData.item(1, col)
        if item:
            val = item.text().strip()
        else:
            val = ""
            
        if val:
            content += formatMetaData(name, val, 12)
            
    files.append((path, content))
    
    ####################################################################################################################
    # Label & Status
    # In plain text
    
    for mdl, path in [
        (mw.mdlStatus, "status.txt"),
        (mw.mdlLabels, "labels.txt")
    ]:
        
        content = ""
        
        # We skip the first row, which is empty and transparent
        for i in range(1, mdl.rowCount()):
            color = ""
            if mdl.data(mdl.index(i, 0), Qt.DecorationRole) != None:
                color = iconColor(mdl.data(mdl.index(i, 0), Qt.DecorationRole)).name(QColor.HexRgb)
                color = color if color != "#ff000000" else "#00000000"
                
            text = mdl.data(mdl.index(i, 0))
            
            if text:
                content += "{name}{color}\n".format(
                    name=text,
                    color="" if color == "" else ":" + " " * (20 - len(text)) + color
                )
                
        files.append((path, content))
        
    ####################################################################################################################
    # Characters
    # In a character folder
    
    path = os.path.join("characters", "{name}.txt")
    mdl = mw.mdlCharacter
    
    # Review characters
    for c in mdl.characters:
        
        # Generates file's content
        content = ""
        for m in characterMap:
            val = mdl.data(c.index(m.value)).strip()
            if val:
                content += formatMetaData(characterMap[m], val, 20)
                
        # Character's color:
        content += formatMetaData("Color", c.color().name(QColor.HexRgb), 20)
        
        # Character's infos
        for info in c.infos:
            content += formatMetaData(info.description, info.value, 20)
            
        # generate file's path
        cpath = path.format(name="{ID}-{slugName}".format(
            ID=c.ID(),
            slugName=slugify(c.name())
        ))
        
        # Has the character been renamed?
        if c.lastPath and cpath != c.lastPath:
            moves.append((c.lastPath, cpath))
            
        # Update character's path
        c.lastPath = cpath
        
        files.append((cpath, content))
        
    ####################################################################################################################
    # Texts
    # In an outline folder
    
    mdl = mw.mdlOutline
    
    # Go through the tree
    f, m, r = exportOutlineItem(mdl.rootItem)
    files += f
    moves += m
    removes += r
    
    # Writes revisions (if asked for)
    if settings.revisions["keep"]:
        files.append(("revisions.xml", mdl.saveToXML()))
        
    ####################################################################################################################
    # World
    # Either in an XML file, or in lots of plain texts?
    # More probably text, since there might be writing done in third-party.
    
    path = "world.opml"
    mdl = mw.mdlWorld
    
    root = ET.Element("opml")
    root.attrib["version"] = "1.0"
    body = ET.SubElement(root, "body")
    addWorldItem(body, mdl)
    content = ET.tostring(root, encoding="UTF-8", xml_declaration=True, pretty_print=True)
    files.append((path, content))
    
    ####################################################################################################################
    # Plots (mw.mdlPlots)
    # Either in XML or lots of plain texts?
    # More probably XML since there is not really a lot if writing to do (third-party)
    
    path = "plots.xml"
    mdl = mw.mdlPlots
    
    root = ET.Element("root")
    addPlotItem(root, mdl)
    content = ET.tostring(root, encoding="UTF-8", xml_declaration=True, pretty_print=True)
    files.append((path, content))
    
    ####################################################################################################################
    # Settings
    # Saved in readable text (json) for easier versioning. But they mustn't be shared, it seems.
    # Maybe include them only if zipped?
    # Well, for now, we keep them here...
    
    files.append(("settings.txt", settings.save(protocol=0)))
    
    return (files, removes, moves)
    #

def moveFiles(dir, folder, moves):
        global cache
        #Moving files that have been renamed:
        LOGGER.debug("Moving files that have been renamed:")
        import operator as oper #For its itemgetter().
        moves.sort(key = oper.itemgetter(0), reverse = True) #Sort in place by 0-th item of every tuple in 'moves'.
        
        for old, new in moves:
            
            #Every 'old' shall come in order, as tuples in 'moves' are sorted by 'old'-s.
            #
            #If they are sorted in ascending order,
            #then renaming a/b/c to a/d/e shall rename dir. a/b to a/d, and a/b/c shall reference an inexistent file, so c shall not be renamed to e.
            #That could be fixed by updating every upcoming 'old', but that would make this unnecessarily complicated...
            #
            #If they are sorted in descending order,
            #then renaming a/b/c to a/d/e shall move c to a/d and rename it to e (in one go), then attempt to rename a/b to a/d (which may already exist and be not empty).
            #That is less complicated, however we shall beware 'new'-s being existent non-empty dirs.
            #
            #If we could detect, that a simple dir.-renaming would be sufficient, we could go with ascending order,
            #but renaming a tree leaves us with potential renames of subdirs, so we do need descending order.
            #If there is a smarter way, feel free to implement.
            
            #Get full path:
            oldPath = os.path.join(dir, folder, old)
            newPath = os.path.join(dir, folder, new)
            
            #Windows file system is case-insensitive, so renaming things only by changing case will not lead to renaming actual files and folders!
            bRenamingToSame = (oldPath.casefold() == newPath.casefold())
            
            bMoved = False
            
            #Move the old file to the new place:
            try:
                if not bRenamingToSame:
                    LOGGER.debug("Making dirs: '{}'.".format(os.path.dirname(newPath)))
                    os.makedirs(os.path.dirname(newPath), exist_ok=True) #Ensure the dir. to move to exists just in case.
                    LOGGER.debug("Made dirs: '{}'.".format(os.path.dirname(newPath)))
                    
                if bRenamingToSame:
                    bMoved = True #We still pretend we've moved, because we want to update cache!
                    LOGGER.debug("'%s' matches case-insensitively '%s', should not rename.", newPath, oldPath)
                elif not os.path.isdir(newPath) or not (len(os.listdir(newPath)) > 0):
                    LOGGER.debug("* Renaming/moving {} to {}".format(old, new))
                    os.replace(oldPath, newPath)
                    bMoved = True
                    LOGGER.debug("* Renamed/moved {} to {}".format(old, new))
                    #
                else:
                    bMoved = True #We pretend we've moved it.
                    LOGGER.debug(f"'{newPath}' exists and is not empty, will not replace already moved files.")
                    #
                #
            except FileNotFoundError:
                #Also check for PermissionError!
                #Maybe parent folder has been renamed.
                LOGGER.error("File '%s' does not exist!", oldPath)
                errorReport.append((newPath, "IS NOT RENAMED"))
                #
            except PermissionError as er:
                errorReport.append((newPath, er.strerror))
                #
                
            except OSError as er: #Just in case.
                errorReport.append((newPath, er.strerror))
                LOGGER.error(er)
                #
                
            #Update cache, but only if move succeeded!
            LOGGER.debug("Update cache, but only if move succeeded!")
            cache2 = {}
            
            for f in cache:
                LOGGER.debug("f in cache is '%s'.", f)
                
                #There could be keys like 'a', 'a/a', and 'a/a/a', and if 'old' is 'a', then all 'a'-s are replaced by 'new', whatever it may be!
                #Moreover: suppose after a save 'cache' has keys 'a', 'a/b' and 'a/b/c'.
                #'a' is renamed to 'ab'.
                #First 'a/b/c' shall be replaced with 'ab/b/c'.
                #Then 'a/b' shall be -- with 'ab/b'.
                #Then 'a' shall be replaced with 'ab' for each key containing 'a'.
                #Now we have in cache: 'ab', 'abb/b' and 'abb/b/c'.
                #But what actually is on disk is: 'ab', 'ab/b' and 'ab/b/c'.
                #Solution: we must match 'a', but not 'ab'.
                #In other words, we exclude what we've already renamed.
                
                if f.find(old) > -1 and f.find(new) == -1:
                    LOGGER.debug("f2 = f.replace(old = '%s', new = '%s').", old, new)
                    f2 = f.replace(old, new, count = 1) #If 'f' has multiple 'old'-s, we don't want to replace all of them!
                    #
                else:
                    f2 = f
                    #
                    
                LOGGER.debug("f2 is '%s'.", f2)
                
                if f2 != f:
                    LOGGER.debug("  * Updating cache: %s, %s", f, f2)
                cache2[f2] = cache[f] #Move content between caches regardless.
            if bMoved:
                cache = cache2
            else:
                LOGGER.debug(f"Has not updated cache: failed to rename/to move '{old}' to '{new}'!")
                #
            #end of for in moves.
            
        #

def saveProject(zip=None):
    """
    Saves the project. If zip is False, the project is saved as a multitude of plain-text files for the most parts
    and some XML or zip? for settings and stuff.
    If zip is True, everything is saved as a single zipped file. Easier to carry around, but does not allow
    collaborative work, versioning, or third-party editing.
    @param zip: if True, saves as a single file. If False, saves as plain-text. If None, tries to determine based on
    settings.
    @return: a pair of (bProjectSaved, errorReport). bProjectSaved is True, if successful, False otherwise. errorReport is an empty list, if successful, a list of (problematicFileName, errorInfo)\
 otherwise.
    """
    
    if zip == None:
        zip = settings.saveToZip
        
    LOGGER.info("Saving to: %s", "zip" if zip else "folder")
    
    # List of files to be written
    files = []
    # List of files to be removed
    removes = []
    # List of files to be moved
    moves = []
    
    # MainWindow interaction things.
    mw = mainWindow()
    project = mw.currentProject
    
    # Sanity check (see PR-583): make sure we actually have a current project.
    if project == None:
        LOGGER.error("Cannot save project because there is no current project in the UI.")
        bProjectSaved = False
        return (bProjectSaved, [])
        
    files, removes, moves = prepareToSave()
    
    # We check if the file exist and we have write access. If the file does
    # not exist, we check the parent folder, because it might be a new project.
    if os.path.exists(project) and not os.access(project, os.W_OK) or \
       not os.path.exists(project) and not os.access(os.path.dirname(project), os.W_OK):
        LOGGER.error("You don't have write access to save this project there.")
        bProjectSaved = False
        return (bProjectSaved, [(project, "NO WRITE ACCESS")])
        
    ####################################################################################################################
    # Save to zip
    
    if zip:
        # project = os.path.join(
        #     os.path.dirname(project),
        #     "_" + os.path.basename(project)
        # )
        
        #Save the entire project to a zip-file (atomically, of course):
        atomicWriteRslt = atomicWriteBytes(project, files, bZip = True, compression = compression, fsynchFile = True, fsynchDir = True)
        if atomicWriteRslt["unsuccessful"]:
            #Save failed.
            
            bProjectSaved = False
            saveStatus = (bProjectSaved, [(atomicWriteRslt["failureWith"], atomicWriteRslt["info"])])
        else:
            #Successfully saved.
            bProjectSaved = True
            saveStatus = (bProjectSaved, [])
        return saveStatus
        
    ####################################################################################################################
    # Save to plain text
    
    else:
        global cache
        errorReport = list()
        
        # Project path
        dir = os.path.dirname(project)
        
        # Folder containing file: name of the project file (without .msk extension)
        folder = os.path.splitext(os.path.basename(project))[0]
        
        # Debug
        LOGGER.debug("Saving to folder %s", folder)
        
        LOGGER.debug("'files' == '%s'.", str([filename for filename, content in files]))
        LOGGER.debug("'moves' == '%s'.", str(moves))
        if not cache:
            LOGGER.debug("'cache' keys == '[]'.")
        else:
            LOGGER.debug("'cache' keys == '%s'.", str(list(cache)))
        
        # If cache is empty (meaning we haven't loaded from disk), we wipe folder, just to be sure.
        if not cache and os.path.exists(os.path.join(dir, folder)):
            try:
                shutil.rmtree(os.path.join(dir, folder))
                #
            except:
                pass
                #end of except.
            #end of if.
            
        #moveFiles(dir, folder, moves)
        
        #Writing files:
        LOGGER.debug("We are writing files to a folder!")
        
        #First a saving progress file has to be opened:
        try:
            #It turns out, the code above removes 'folder', if there is no cache!
            #If it is removed, we can't open cstSavingProgressFileName EVEN FOR WRITING!
            #The folder has to exist by now! But it doesn't!
            os.makedirs(os.path.join(dir, folder), exist_ok=True)
            #For testing purposes:
            #raise Exception()
            savingProgressFile = open(os.path.join(dir, folder, cstSavingProgressFileName), "wt")
            #
        except:
            LOGGER.warning("Cannot open '%s'!  ", cstSavingProgressFileName)
            LOGGER.warning("Will have to save without reporting progress!")
            LOGGER.warning("If you crash mid-save, recovery is not guaranteed!")
            #Create a back-up writable stream:
            savingProgressFile = io.StringIO()
            #Will os.fsync() work on savingProgressFile.fileno(), if it is an io.StringIO???
            #No, it will not: io.StringIO has no .fileno()!
            #Thus an io.UnsupportedOperation is raised, before os.fsync() is even called!
            #But writeLinesAsap() handles that for us.
            #
            
        #By now errorReport is not necessarily an empty list.
        #If atomicWriteMultiple() populate it, we'll know there were failures.
        
        atomicWriteMultiple(dir, folder, files, cache, savingProgressFile, errorReport, fsynchFile = True, fsynchDir = True)
        savingProgressFile.close()
        
        #Removing phantoms:
        #(this could be dangerous, if atomicWriteMultiple fails!)
        #(heck, this CAN be dangerous on case-insensitive systems (Windows), if 'file' is renamed to 'FILE'!)
        #(on case-sensitive systems such renaming shall cause 'FILE' to appear (due to writing it with atomicWriteMultiple()) alongside 'file')
        #(then 'file' is detected as missing from the project and deleted from 'cache' and off disk)
        #(it's just like a rename)
        #(however on case-insensitive systems (Windows) such renaming shall write to 'file' without creating a new entry)
        #(then 'file' is STILL detected as missing from the project and DELETED from 'cache' and off disk!)
        #(it's like just removing!)
        #(a case-insensitive cache fixes this problem for case-insensitive systems,
        # but leaves old files, polluting the project and leading to ambiguity during project-load, on case-sensitive systems)
        #(a case-sensitive cache (like it's been) must beware!)
        
        #And so, if ANYTHING has failed to be written (be it a completely new file, an updated file or a move/rename),
        #we'd better not touch already existing files!
        #Yes, between saves we may have created, changed, moved, renamed or deleted items in the project,
        #and if we fail to write newest information, we'll not actually delete things off disk,
        #so after a close-without-saving, a crash or a power outage there will be ghost files
        #(which will result in deleted items being restored).
        #But that's better, than buggily deleting things!
        
        if len(errorReport) < 1:
            #We've definitely written every file from 'files'.
            #'cache' is up to date, but may contain expired entries.
            
            newFileNames = [p for p, c in files]
            newNameFor = dict(moves) #List of tuples is easily converted to a dict.
            expiredCacheEntries = []
            
            LOGGER.debug("Removing phantoms:")
            
            for cachedPath in cache:
                if cachedPath not in newFileNames:
                    #Expired. It must have been deleted or moved/renamed.
                    #If it's been deleted, atomicWriteMultiple() can't have possibly failed on it (it doesn't write removed items).
                    #But, if it's been moved/renamed, we should check for a successful move/rename.
                    #(We've already checked for success, though.)
                    
                    #if cachedPath in newNameFor and os.path.join(dir, folder, newNameFor[cachedPath]) in problematicFileNames:
                        #Move/rename failed.
                        #No deletion.
                        
                    #Since writing has succeeded, we may get rid of cachedPath.
                    #But we check for renaming to itself!
                    
                    LOGGER.debug("Found phantom: '%s'.", cachedPath)
                    
                    bMustDeleteOld = False
                    
                    #cachedPath always leads to files, but newNameFor may specify dir-renaming!
                    #Thus any folder.txt would be treated as deleted (since path to it is not in newNameFor!)
                    #So we have to take a substring of cachedPath and check IT to be in newNameFor!
                    
                    trueCachedPath = cachedPath #Remember cachePath before modifications!
                    
                    #If already in newNameFor, 'while' will be skipped.
                    #If not, try variations of cachedPath, until match found.
                    #If it's never found, exit, when cachedPath is a "".
                    
                    while cachedPath not in newNameFor and cachedPath != "":
                        LOGGER.debug("'%s' not mentioned in moves/renames.", cachedPath)
                        cachedPathComps = cachedPath.split(os.sep)
                        cachedPathComps.pop()
                        cachedPath = os.sep.join(cachedPathComps) #Yes, that's how a list is joined.
                        #
                    if cachedPath in newNameFor and newNameFor[cachedPath].casefold() == cachedPath.casefold():
                        #Must not delete off disk yet!
                        #Names match case-insensitively!
                        #Further checks are required!
                        
                        LOGGER.debug("Case-insensitive match found: '%s' == '%s'.", cachedPath, newNameFor[cachedPath])
                        
                        #Let's do this right this time.
                        #Find where cachedPath and newNameFor[cachedPath] diverge:
                        
                        i = 0
                        allowedIndices = range(len(cachedPath))
                        while i in allowedIndices and cachedPath[i] == newNameFor[cachedPath][i]:
                            i += 1
                            #
                        #We bet on cache's case-sensitivity, so cachedPath and newNameFor[cachedPath] HAVE to be different, so a match HAS to be found!
                        #But what, if there was a rename to itself?
                        #Then cachedPath SHOULD already be in newFileNames!
                        #If it's not, the names HAVE to differ!
                        #But I'm better off paranoid!
                        
                        if i not in allowedIndices:
                            i = len(cachedPath)
                            #
                        sharedPathComp = cachedPath[0:i] #Could be empty, have no slashes, have trailing slashes or nontrailing ones!
                        sharedPath = os.path.join(dir, folder, sharedPathComp)
                        #sharedPath could point to 'folder' with a trailing slash, to a prefix (with potential trailing slash) inside 'folder', or it could go even deeper.
                        
                        #If there are paths 'a/b/c' and 'a/b/cc', and 'cc' is renamed to 'cC',
                        #sharedPath becomes 'a/b/c' -- an existing dir. that has NOTHING to do with the rename!
                        #So we shall always look in its dirname!
                        
                        try:
                            entries = os.listdir(os.path.dirname(sharedPath)) #Entries in 'folder' or deeper.
                            #
                        except Exception as er:
                            #Maybe, os.listdir() failed?
                            LOGGER.warning("Can't read dir. '%s': %s.", os.path.dirname(sharedPath), str(er))
                            entries = [] #This should prevent deletion.
                            #
                        necessaryPrefix = os.path.basename(sharedPath) #Could be empty or a prefix inside 'folder' or inside 'folder''s subtrees.
                        oldSepI = cachedPath.find(os.sep, i)
                        if oldSepI == -1:
                            oldSepI = len(cachedPath)
                        oldName = necessaryPrefix + cachedPath[i:oldSepI]
                        newSepI = newNameFor[cachedPath].find(os.sep, i)
                        if newSepI == -1:
                            newSepI = len(newNameFor[cachedPath])
                        newName = necessaryPrefix + newNameFor[cachedPath][i:newSepI]
                        
                        #If an entry in 'entries' has both oldName and newName,
                        #then we are on a case-sensitive file system, must delete.
                        #Otherwise it's a case-insensitive FS, must not delete.
                        
                        bMustDeleteOld = (oldName in entries and newName in entries)
                        #end of cachedPath and newNameFor[cachedPath] match case-insensitively.
                    else:
                        #They don't match case-insensitively, or there was no move/rename, just a deletion.
                        #It's safe to delete on any file system.
                        bMustDeleteOld = True
                        LOGGER.debug("Safe move/rename or deletion.")
                        #
                    LOGGER.debug(f"cachedPath is now '{cachedPath}', trueCachedPath is now '{trueCachedPath}'.")
                    
                    bDeletedOld = False
                    
                    LOGGER.debug(f"Must delete '{trueCachedPath}'?.")
                    LOGGER.debug(str(bMustDeleteOld))
                    
                    if bMustDeleteOld:
                        fullCachedPath = os.path.join(dir, folder, trueCachedPath)
                        try:
                            LOGGER.debug("* Removing '%s'.", trueCachedPath)
                            os.remove(fullCachedPath) #Only files are cached, so no need to use os.rmdir().
                            bDeletedOld = True
                            LOGGER.debug("* Removed '%s'.", trueCachedPath)
                            #
                        except FileNotFoundError as er:
                            #Already deleted, must notify cache:
                            bDeletedOld = True
                            LOGGER.debug("Already doesn't exist: '%s'.", trueCachedPath)
                            #
                        except OSError as er:
                            LOGGER.debug("Can't remove '%s': %s.", trueCachedPath, er.strerror)
                            #
                        #
                    #If no need to delete, remove expired entry from 'cache' in any case;
                    #however, if must delete, only remove it if a deletion has taken place:
                    
                    if not bMustDeleteOld or bDeletedOld:
                        expiredCacheEntries.append(trueCachedPath)
                        #
                    #end if cachedPath expired.
                #end of for cachedPath in cache.
                
            #Done iterating 'cache', so it should be safe to remove keys:
            for cachedPath in expiredCacheEntries:
                cache.pop(cachedPath)
                #
            #end of if len(errorReport) < 1.
        else:
            #There were some errors during writing, so, maybe, a rename failed?
            LOGGER.warning("Some changes unsaved, won't remove anything!")
            #
        #
        
        #Removing empty directories:
        LOGGER.debug("Removing empty directories in 'outline':")
        #Prev. os.walk() was called incorrectly!
        #It first visited top-level, then walked down!
        #To delete successfully, we must walk dirs from bottom up!
        
        emptyDirs = []
        
        for root, dirs, files in os.walk(os.path.join(dir, folder, "outline"), topdown = False):
            LOGGER.debug(f"root == {root}, dirs == {dirs}, files == {files}.")
            nSubdirs = len(dirs)
            
            if nSubdirs == 0:
                #Cur. 'root' is leaf of dir. tree.
                if len(files) == 0:
                    #It is also empty.
                    emptyDirs.append(root)
                    #end of if empty.
                #end of if leaf.
            else:
                #Cur. 'root' is not leaf of dir. tree.
                #Delete empty dirs in 'root':
                
                nDeletions = 0
                
                for dir in dirs:
                    LOGGER.debug(f"dir == {dir}.")
                    newDir = os.path.join(root, dir)
                    if newDir in emptyDirs:
                        try:
                            LOGGER.debug("* Removing empty directory: '%s'.", newDir)
                            #LOGGER.debug("(no actual removal)")
                            if os.path.isdir(newDir):
                                os.rmdir(newDir) #I don't trust os.removedirs(): it tries to remove every path component in its argument, and I'm better off controlling the process.
                            nDeletions += 1 #Count it as a deletion is any case.
                            LOGGER.debug("* Removed empty directory: '%s'.", newDir)
                            #
                        except Exception as er:
                            # Directory not empty, we don't remove.
                            LOGGER.debug("Directory '%s' not empty, won't remove: %s.", newDir, str(er))
                            #end of except.
                        #end of if newDir empty.
                    #end of for dir in dirs.
                    
                #If deleted all subdirs, 'root' may have become empty:
                if nDeletions == nSubdirs and len(files) == 0:
                    emptyDirs.append(root)
                    #
                #end of else not leaf.
            #end of for in os.walk().
            
        #The "outline" folder should not be deleted, even if it's empty!
        
        bProjectSaved = False
        
        # Write the project file's content
        try:
            atomicWriteRslt = atomicWriteText(project, "1") #Write format number (whatever purpose it serves).
            if atomicWriteRslt["unsuccessful"]:
                #We are supposed to write the error report to display it to user.
                errorReport.append((atomicWriteRslt["failureWith"], atomicWriteRslt["info"]))
                bProjectSaved = False
                #
            else:
                bProjectSaved = True
            #end of try.
        except Exception as e:
            #PermissionError is handled inside 'atomicWrite...' function family and never reaches us.
            #And we've compiled the error report in any case...
            #If an exception occurs, it was not handled by 'atomicWrite...'.
            
            LOGGER.error(e)
            bProjectSaved = False
            #end of except.
        if len(errorReport) > 0:
            bProjectSaved = False
            #
        #Retrieve list of filenames matching 'project' (should be one item):
        filenames = [filename for filename, info in errorReport if filename == project]
        if project in filenames:
            bProjectSaved = False
        return (bProjectSaved, errorReport)


import time

def writeLinesAsap(openedFile, lines):
    """
    Takes:
    openedFile is an opened-file object (could be a nonfile stream).
        Should be opened in text mode!
    lines is an array of strings or a string.
    Does:
    Writes textual 'lines' to disk ASAP.
    'lines' are saved in openedFile.
    """
    
    openedFile.writelines(lines)
    openedFile.flush()
    try:
        os.fsync(openedFile.fileno())
        #end of try.
    except io.UnsupportedOperation:
        #openedFile is not a file, but a more general stream.
        pass
        #But what, if os.fsync() itself fails?..
        #Can we detect that?..
        #end of except.
    #

def atomicWriteMultiple(dir, folder, files, cache, savingProgressFile, errorReport, fsynchFile = True, fsynchDir = True):
    """
    Takes:
    dir is the dir, in which the .msk file resides.
    folder is the name of the folder in dir, to which the project is saved.
    files is an array of pairs (path, content).
        Each path is a relative string path (to folder).
        Each content is the content of the file at path.
    cache maps each path to each content for caching purposes.
    savingProgressFile is an object received from 'open()'ing the file needed to save saving progress, which is supposed to help with recovering partially saved projects.
    errorReport is a list of pairs (filename, errorInfo), which is populated by this function.
    Does:
    Writes content to files atomically, like atomicWriteBytes(), but operates on multiple files.
    To survive crashes, content of all files is first saved in temp. files.
    Once it is, it is atomically moved into actual files.
    That way a copy of the poject remains untouched, before another copy is made.
    """
    
    #For each path in files:
    #Construct filename (the full path).
    #Create dirs in the full path lazily.
    #If cached, do nothing with this file.
    #If not cached:
    #Check, if the full path exists.
    #If exists, try to get mode of the full path (for setting rights).
    #Construct temp. path.
    #Set rights to the temp. file BEFORE replacing, allowing readers to see correct perms.
    #Write to temp. file (AND MAYBE CACHE).
    #
    #Once contents have been saved to temp. files:
    #
    #For each path in files (again):
    #Construct filename (the full path).
    #Construct temp. path.
    #Now replace target file's data with actual data from the temp. file.
    #Maybe synchronise dir..
    #Cache saved content.
    #
    #Try removing temp. files, if exist.
    
    #They told me it was too much logging, so uncomment, if you need logging.
    
    #LOGGER.debug("ATOMIC WRITE MULTIPLE: beginning.")
    
    badTmpFiles = list()
    filesNeedingSaving = []
    
    #For each path in files:
    
    for path, content in files:
        
        #We do not want to process the saving progress file accidentally!
        if path == cstSavingProgressFileName:
            continue
            #
            
        #Construct filename (the full path):
        filename = os.path.join(dir, folder, path)
        
        #Create dirs in the full path lazily:
        os.makedirs(os.path.dirname(filename), exist_ok=True)
        
        #Check, if content is in cache, and write, if necessary:
        if path not in cache or cache[path] != content:
            LOGGER.debug("* Writing file {} ({})".format(path, "not in cache" if path not in cache else "different"))
            
            filesNeedingSaving.append((path, content))
            writeLinesAsap(savingProgressFile, [path, "\n", SavingProgress.PENDING, "\n"])
            
            #LOGGER.debug(f"ATOMIC WRITE MULTIPLE: size of content: {len(content)}.")
            
            try:
                #Check, if exists:
                bTargetExists = os.path.exists(filename)
                
                #If exists, try to get mode of the full path (for setting rights).
                if bTargetExists:
                    try:
                        targetMode = os.stat(filename).st_mode & 0o777
                    except OSError:
                        targetMode = None
                        #
                    #
                else:
                    targetMode = None
                    #
                #
                
                #Construct temp. path:
                
                tmpFilename = filename + cstTmpFileSuf
                #LOGGER.debug("ATOMIC WRITE MULTIPLE: temp. path is '%s'.", tmpFilename)
                
                try:
                    #Set rights BEFORE replacing, allowing readers to see correct perms:
                    #Maybe, should create the file first before changing mode?
                    #But we open it later!
                    #And it doesn't work on Windows in any case.
                    #May want to use "pypi.org/project/oschmod/" in the future.
                    #For now it does nothing useful, but just you wait!
                    
                    if targetMode is not None:
                        if os.path.exists(tmpFilename):
                            #LOGGER.debug("ATOMIC WRITE MULTIPLE: changing mode of temp. path '%s'.", tmpFilename)
                            os.chmod(tmpFilename, targetMode)
                            #LOGGER.debug("ATOMIC WRITE MULTIPLE: changed mode of temp. path '%s'.", tmpFilename)
                            #
                        else:
                            #LOGGER.debug("ATOMIC WRITE MULTIPLE: temp. path '%s' does not exist, won't change mode.", tmpFilename)
                            pass
                            #
                        #
                    
                    #Write to temp. file (and maybe cache???):
                    
                    #LOGGER.debug("ATOMIC WRITE MULTIPLE: opening temp. path '%s' for writing.", tmpFilename)
                    
                    #Handle 'newline' for open()...
                    if type(content) == bytes:
                        openingMode = "wb"
                        encoding = None
                        newline = None
                    else:
                        openingMode = "wt"
                        encoding="utf8"
                        newline = "\n"
                        
                    #May want to open with os.open() and add os.O_SYNC in case there is write-caching enabled!
                    #But os.O_SYNC is not available on Windows!
                    
                    with open(tmpFilename, openingMode, encoding=encoding, newline=newline) as f:
                        writeLinesAsap(savingProgressFile, [path, "\n", SavingProgress.OPENED_TMP, "\n"])
                        contentModTimeNsBefore = os.stat(tmpFilename).st_mtime_ns #Remember content mod. time before modifying it.
                        #LOGGER.debug("ATOMIC WRITE MULTIPLE: writing data to temp. path '%s'.", tmpFilename)
                        
                        f.write(content) #Content may be empty!
                        
                        #LOGGER.debug("ATOMIC WRITE MULTIPLE: flushing temp. path '%s'.", tmpFilename)
                        writeLinesAsap(savingProgressFile, [path, "\n", SavingProgress.WRITTEN_TMP, "\n"])
                        
                        f.flush()
                        
                        writeLinesAsap(savingProgressFile, [path, "\n", SavingProgress.FLUSHED_TMP, "\n"])
                        
                        if fsynchFile:
                            #LOGGER.debug("ATOMIC WRITE MULTIPLE: synchronising temp. path '%s'.", tmpFilename)
                            os.fsync(f.fileno()) #This causes to initiate actual writing to disk, but apparently does not guarantee the write finishes???
                            #
                        #
                    
                    #During testing I've noticed, that, even though open() must've closed the file, it may be still being written, so there is no guarantee it is saved!
                    #HOWEVER!
                    #If 'content' is empty, there will be no changes in content mod. time, since a newly truncated file is already empty!
                    
                    writeLinesAsap(savingProgressFile, [path, "\n", SavingProgress.SAVED_TMP, "\n"])
                    statusMessage(f"Saved '{tmpFilename}'.", duration = 1000, importance = 2)
                    LOGGER.debug("ATOMIC WRITE MULTIPLE: saved actual data at temp. path '%s'.", tmpFilename)
                    
                    #This may be superfluous in any case...
                    #But I'll leave it here just in case.
                    
                    contentModTimeNsAfter = os.stat(tmpFilename).st_mtime_ns
                    timeLoopStarted = time.time_ns()
                    timeoutMs = 2000
                    timeoutNs = 2000000000
                    
                    #statusMessage(f"Waiting for writing '{tmpFilename}'...", duration = timeoutMs, importance = 2)
                    
                    while len(content) > 0 and contentModTimeNsAfter <= contentModTimeNsBefore and (time.time_ns() - timeLoopStarted < timeoutNs or len(content) == 0):
                        #Don't waste time:
                        break
                        
                        #Check for when the file is committed to disk:
                        #contentModTimeNsAfter = os.stat(tmpFilename).st_mtime_ns
                        #
                    if time.time_ns() - timeLoopStarted < timeoutNs or len(content) == 0:
                        #Detected content mod. time change in under timeoutNs nanoseconds or written nothing to file.
                        pass
                        #
                    else:
                        #File hasn't changed in timeoutNs nanoseconds, we may have missed the update (or file is taking too long to be written).
                        
                        pass
                        
                        #statusMessage(f"Maybe unsaved '{tmpFilename}'???", duration = 1000, importance = 2)
                        #LOGGER.warning("ATOMIC WRITE MULTIPLE: cannot be sure, whether the file is saved!")
                        #LOGGER.warning("ATOMIC WRITE MULTIPLE: dare we replace it???")
                        
                        #Nah, it should be closed, flushed and on disk by now, so os.replace() should work.
                        #But what about restoring from back-up? What, if replace does fail?
                        #
                        #I read fsync() guarantees data- and metadata-writing.
                        #So this entire check is a bust???
                        #
                    #Proceed to the next file!
                    #end of try.
                except PermissionError as er:
                    LOGGER.error("Cannot open file " + tmpFilename + " for writing: " + er.strerror)
                    errorReport.append((tmpFilename, er.strerror))
                    #
                except OSError as er:
                    #This may need extended handling.
                    LOGGER.error(er)
                    errorReport.append((tmpFilename, er.strerror))
                    #
                finally:
                    #DO THIS LATER!
                    pass
                    #
                
                #end of try/except/finally.
            except Exception as er:
                #I realise now I've added an extra 'try'...
                #There should be no errors here...
                #But we'll log things just in case:
                LOGGER.error(er)
                #
            
            #Maybe, not cache yet?
            #cache[path] = content
            #end of if not in cache.
        #end of for file in files.
        
    #Saved everything in temp. files, time to replace data at actual path with actual data atomically.
    
    for path, content in filesNeedingSaving:
        bSavedSuccessfully = False
        #Construct filename (the full path).
        filename = os.path.join(dir, folder, path)
        #Construct temp. path.
        tmpFilename = filename + cstTmpFileSuf
        
        #Before trying to replace:
        PROBLEMATICFILES = [FILENAME for FILENAME, ERRORSTR in errorReport]
        if tmpFilename in PROBLEMATICFILES:
            #Treat it as a failure to save contents to the actual filename:
            errorReport.append((filename, "NOT SAVED"))
            #
        
        else:
            #Now replace target file's data with actual data from the temp. file.
            try:
                LOGGER.debug("ATOMIC WRITE MULTIPLE: replacing data at actual path '%s' with actual data atomically.", filename)
                os.replace(tmpFilename, filename)
                writeLinesAsap(savingProgressFile, [path, "\n", SavingProgress.SAVED, "\n"])
                bSavedSuccessfully = True
                LOGGER.debug("ATOMIC WRITE MULTIPLE: successfully replaced.")
                #
            except FileNotFoundError as er:
                #Should check for FileNotFoundError and PermissionError!
                badTmpFiles.append(tmpFilename)
                errorReport.append((filename, "NOT SAVED"))
                #
            except PermissionError as er:
                errorReport.append((filename, er.strerror))
            finally:
                pass
                
            #end of else replace.
            
        #Maybe synchronise dir.:
        
        if fsynchDir:
            #Heighten chances to survive crashes:
            try:
                #LOGGER.debug("ATOMIC WRITE MULTIPLE: opening dir. '%s'.", os.path.dirname(filename))
                #I must be doing this incorrectly, but my Python has no os.O_DIRECTORY???
                #dirFd = os.open(os.path.dirname(path), os.O_DIRECTORY)
                dirFd = os.open(os.path.dirname(filename), os.O_RDONLY)
                #LOGGER.debug("ATOMIC WRITE MULTIPLE: opened dir. '%s'.", os.path.dirname(filename))
                
                try:
                    #LOGGER.debug("ATOMIC WRITE MULTIPLE: synchronising dir. '%s'.", os.path.dirname(filename))
                    os.fsync(dirFd)
                    #LOGGER.debug("ATOMIC WRITE MULTIPLE: synchronised dir. '%s'.", os.path.dirname(filename))
                    #
                except:
                    LOGGER.error("ATOMIC WRITE MULTIPLE: failed to synchronise dir. '%s'!", os.path.dirname(filename))
                    #
                finally:
                    #LOGGER.debug("ATOMIC WRITE MULTIPLE: closing dir. '%s'.", os.path.dirname(filename))
                    os.close(dirFd)
                    #LOGGER.debug("ATOMIC WRITE MULTIPLE: closed dir. '%s'.", os.path.dirname(filename))
                    #
                #
            
            except:
                LOGGER.debug("ATOMIC WRITE MULTIPLE: cannot open dir. '%s' for some reason.", os.path.dirname(filename))
                LOGGER.debug("ATOMIC WRITE MULTIPLE: will not synchronise the dir..")
                #
            #
            
        #Cache saved content.
        if bSavedSuccessfully:
            cache[path] = content
            #
        #end of for.
        
    #In case exceptions occur before os.replace():
    #Try removing temp. file, if exists:
    for tmpFilename in badTmpFiles:
        try:
            if os.path.exists(tmpFilename):
                #LOGGER.debug("ATOMIC WRITE MULTIPLE: deleting temp. file '%s'.", tmpFilename)
                os.unlink(tmpFilename)
                #LOGGER.debug("ATOMIC WRITE MULTIPLE: deleted temp. file '%s'.", tmpFilename)
                #
            else:
                #LOGGER.debug("ATOMIC WRITE MULTIPLE: already deleted temp. file '%s'.", tmpFilename)
                pass
                #
        except OSError:
            pass
        #
    #LOGGER.debug("ATOMIC WRITE MULTIPLE: ending.")
    #

def atomicWriteBytes(path, data, bZip = False, compression = None, fsynchFile = True, fsynchDir = True):
    """
    Takes:
    path is a string path to the file.
    data is either bytes content (if bZip == False), or a list of pairs (filename, content) (if bZip == True).
        If bZip == True, each filename is a string filename, and each content is string or bytes content.
    bZip is a boolean, indicating, whether to use zipping. It changes the semantics of 'data' argument.
    compression is the ZIP compression method to use when writing the archive (if bZip == True). Refer to zipfile.ZipFile's 'compression' parameter.
    fsynchFile is a boolean for whether to use os.fsync() on the temp. file.
    fsynchDir is a boolean for whether to try to use os.fsync() on the directory, to which the file is saved.
    Does:
    Writes bytes to path atomically.
    This is a better strategy, than using 'with open(path, "w")', as without atomicity data may be lost.
    Believe me, I've had my machine crash mid-save.
    The file in question was zeroed instead of saved!
    Returns:
    a dict containing keys:
        "unsuccessful" -- whether atomic write failed or not.
            It should be checked upon this func. completion: if retVal["unsuccessful"]: examineItFurther().
            If it's False, no examination is needed.
        "info" -- a string describing the failure, if any.
            Is empty on success.
        "failureWith" -- a string path that has caused the problem, if at all.
            Is empty on success.
    """
    
    #Check, if path exists.
    #If exists, try to get mode.
    #Construct temp. path.
    #Set rights to the temp. file BEFORE replacing, allowing readers to see correct perms.
    #Write to temp. file.
    #Now replace target file's data with actual data from the temp. file.
    #Maybe synchronise dir..
    #In case exceptions occur before os.replace():
    #Try removing temp. file, if exists.
    
    #Apparently, there is a lot of logging going on.
    #If anyone needs it, just uncomment.
    
    #LOGGER.debug("ATOMIC WRITE: beginning.")
    
    retVal = {"unsuccessful": False, "info": "", "failureWith": ""}
    bRecursion = False #Recursion is required in a specific case, trust me!
    
    #Check, if exists:
    bTargetExists = os.path.exists(path)
    
    #If exists, try to get mode:
    if bTargetExists:
        try:
            targetMode = os.stat(path).st_mode & 0o777
        except OSError:
            targetMode = None
            #
        #
    else:
        targetMode = None
        #
    #
    
    #Construct temp. path:
    tmpPath = path + cstTmpFileSuf
    #LOGGER.debug("ATOMIC WRITE: temp. path is '%s'.", tmpPath)
    
    savingProgress = SavingProgress.PENDING
    
    #If this call overflows the stack, there is nothing we can do.
    #However, if we succeed, we enter 'try' and are prepared to catch RecursionError-s with this var set.
    #Why do we recurse?
    #If there are dirs missing, we want to create them, and then to try again.
    #But someone could keep trolling us by deleting the dirs repeatedly!
    
    dir = os.path.dirname(path)
    #Maybe translate:
    dirDelMsg = f"Something keeps deleting directory '{dir}', cannot write file '{path}' there' atomically."
    
    try:
        #Set rights BEFORE replacing, allowing readers to see correct perms:
        #os.fchmod(fd, mode)
        #Or something.
        if targetMode is not None:
            if os.path.exists(tmpPath):
                #LOGGER.debug("ATOMIC WRITE: changing mode of temp. path '%s'.", tmpPath)
                os.chmod(tmpPath, targetMode)
                #LOGGER.debug("ATOMIC WRITE: changed mode of temp. path '%s'.", tmpPath)
                #
            else:
                #LOGGER.debug("ATOMIC WRITE: temp. path '%s' does not exist, won't change mode.", tmpPath)
                pass
                #
            #
        
        #Write to temp. file:
        
        #LOGGER.debug("ATOMIC WRITE: opening temp. path '%s' for writing.", tmpPath)
        
        if bZip:
            zf = zipfile.ZipFile(tmpPath, mode="w")
            
            #LOGGER.debug("ATOMIC WRITE: opened zip file '%s' for writing.", tmpPath)
            
            for filename, content in data:
                zf.writestr(filename, content, compress_type=compression)
                
            #LOGGER.debug("ATOMIC WRITE: written to zip file '%s'.", tmpPath)
            zf.close()
            #LOGGER.debug("ATOMIC WRITE: closed zip file '%s'.", tmpPath)
            #end of if bZip.
        else:
            with open(tmpPath, "wb") as f:
                #LOGGER.debug("ATOMIC WRITE: writing data to temp. path '%s'.", tmpPath)
                f.write(data)
                #LOGGER.debug("ATOMIC WRITE: flushing temp. path '%s'.", tmpPath)
                f.flush()
                if fsynchFile:
                    #LOGGER.debug("ATOMIC WRITE: synchronising temp. path '%s'.", tmpPath)
                    os.fsync(f.fileno())
                    #
                #
            #end of else not bZip.
            
        savingProgress = SavingProgress.SAVED_TMP
        
        LOGGER.debug("ATOMIC WRITE: saved actual data at temp. path '%s'.", tmpPath)
        
        #Now replace target file's data with actual data from the temp. file:
        
        LOGGER.debug("ATOMIC WRITE: replacing data at actual path '%s' with actual data atomically.", path)
        #Should check for FileNotFoundError and PermissionError!
        
        os.replace(tmpPath, path)
        savingProgress = SavingProgress.SAVED
        
        LOGGER.debug("ATOMIC WRITE: successfully replaced.")
        
        #Maybe syncronise dir.:
        
        if fsynchDir:
            #Heighten chances to survive crashes:
            try:
                #LOGGER.debug("ATOMIC WRITE: opening dir. '%s'.", os.path.dirname(path))
                #dirFd = os.open(os.path.dirname(path), os.O_DIRECTORY)
                dirFd = os.open(os.path.dirname(path), os.O_RDONLY)
                #LOGGER.debug("ATOMIC WRITE: opened dir. '%s'.", os.path.dirname(path))
                
                try:
                    #LOGGER.debug("ATOMIC WRITE: synchronising dir. '%s'.", os.path.dirname(path))
                    os.fsync(dirFd)
                    #LOGGER.debug("ATOMIC WRITE: synchronised dir. '%s'.", os.path.dirname(path))
                    #
                except:
                    LOGGER.error("ATOMIC WRITE: failed to synchronise dir. '%s'!", os.path.dirname(path))
                    #
                finally:
                    #LOGGER.debug("ATOMIC WRITE: closing dir. '%s'.", os.path.dirname(path))
                    os.close(dirFd)
                    #LOGGER.debug("ATOMIC WRITE: closed dir. '%s'.", os.path.dirname(path))
                    #
            
            except:
                LOGGER.debug("ATOMIC WRITE: cannot open dir. '%s' for some reason.", os.path.dirname(path))
                LOGGER.debug("ATOMIC WRITE: will not synchronise the dir..")
                
                #end of try/except/finally.
            #end of if fsynchDir.
        #end of try.
    except OSError as er:
        #Errors could happen during:
        #os.chmod(tmpPath, targetMode) (unable to modify permissions),
        #opening/writing to regular or zip files,
        #os.replace(tmpPath, path)
        #
        #It was suggested to set correct perms to temp. files BEFORE writing to them, so readers could see the corect perms.
        #However:
        #I must be doing it wrong, because at the time of changing perms the files do not exist in any case...
        #...and on Windows os.chmod() has little to no effect!
        #It is suggested to use "pypi.org/project/oschmod/" that should work on major platforms.
        #But later.
        #For now the perms are not touched in any case.
        #
        #If we cannot work with temp. files (or cannot atomically move from them to the actual files), we cannot save, report it back to user.
        #Should check for FileNotFoundError and PermissionError (for os.replace)!
        
        LOGGER.error(er)
        retVal["unsuccessful"] = True
        retVal["info"] = er.strerror
        
        #We meticulously check for every related error and decide, with which file the problem is associated:
        #(I don't like what I've written, and there has to be a smarter way, but in certain cases I just can't retrieve a value for retVal["failureWith"] from a list)
        
        if er.errno == errno.EPERM:
            #Cannot open for writing either the temp. file, or the actual file.
            if savingProgress == SavingProgress.SAVED_TMP:
                #Cannot write to the actual file, but has a back-up... which will be erased in 'finally'...
                #After all, this is an atomic write, it must fail, if it doesn't succeed!
                retVal["failureWith"] = path
                #
            else:
                #Failed to write to temp. file, report it:
                retVal["failureWith"] = tmpPath
                #
            #end of if EPERM.
        elif er.errno == errno.ENOENT:
            #Likely the dir. for both 'path' and tmpPath does not exist or tmpPath was deleted by another process or thread.
            if savingProgress == SavingProgress.SAVED_TMP:
                #Woops, the saved temp. file is gone!
                retVal["failureWith"] = tmpPath
                #
            else:
                #Dirs must be inexistent.
                #Attempt creating them:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                #Try again, but beware: when we get to writing, the dirs may be deleted by some genius:
                try:
                    retVal = atomicWriteBytes(path, data, bZip = bZip, compression = compression, fsynchFile = fsynchFile, fsynchDir = fsynchDir)
                    #
                except RecursionError:
                    bRecursion = True
                    #end of except.
                #end of else.
            #end of if ENOENT.
        elif hasattr(errno, "EIO") and er.errno == errno.EIO:
            #Some I/O error.
            if savingProgress == SavingProgress.SAVED_TMP:
                #It happened during os.replace(), but who is the culprit?
                retVal["failureWith"] = tmpPath + " or " + path
                #
            else:
                #It happened with tmpPath.
                retVal["failureWith"] = tmpPath
                #
            #end of EIO.
        elif hasattr(errno, "EACCES") and er.errno == errno.EACCES:
            #Attempt to change permission:
            #(do it later, when we have oschmod)
            if savingProgress == SavingProgress.SAVED_TMP:
                #The target file needs permission change:
                retVal["failureWith"] = path
                #
            else:
                #The temp. file needs permission change:
                retVal["failureWith"] = tmpPath
                #
            #end of EACCES.
        elif hasattr(errno, "EBUSY") and er.errno == errno.EBUSY:
            #Someone opened one of the files exclusively.
            if savingProgress == SavingProgress.SAVED_TMP:
                #Could be any file.
                retVal["failureWith"] = tmpPath + " or " + path
                #
            else:
                #Has to be the temp. file.
                retVal["failureWith"] = tmpPath
                #
            #end of EBUSY.
        elif hasattr(errno, "EXDEV") and er.errno == errno.EXDEV:
            #Moving across file systems, should only happen with os.replace.
            retVal["failureWith"] = path
            #end of EXDEV.
        elif hasattr(errno, "ENOSPC") and er.errno == errno.ENOSPC or hasattr(errno, "EDQUOT") and ER.ERRNO == errno.EDQUOT:
            #Disk full.
            #os.replace() is supposed to remove temp. file, so this should be an error with writing to the temp. file.
            retVal["failureWith"] = tmpPath
            #end of ENOSPC.
        elif hasattr(errno, "EROFS") and er.errno == errno.EROFS:
            #Cannot write to a read-only file system at all!
            retVal["failureWith"] = tmpPath
            #end of EROFS.
        elif hasattr(errno, "EMLINK") and er.errno == errno.EMLINK:
            #Cannot rename.
            retVal["failureWith"] = tmpPath + " or " + path
            #end of EMLINK.
        elif hasattr(errno, "EAGAIN") and er.errno == errno.EAGAIN or hasattr(errno, "EWOULDBLOCK") and er.errno == errno.EWOULDBLOCK:
            #Can't write now, must retry later.
            if savingProgress == SavingProgress.SAVED_TMP:
                #The cause is ambiguous.
                retVal["failureWith"] = tmpPath + " or " + path
                #
            else:
                #It happened when writing to the temp. file.
                retVal["failureWith"] = tmpPath
                #
            #end of EAGAIN/EWOULDBLOCK.
        elif hasattr(errno, "ENAMETOOLONG") and er.errno == errno.ENAMETOOLONG:
            #Path or whatever too long.
            #This should only happen, when saving to a temp. file, as its name is longer, than 'path'.
            retVal["failureWith"] = tempPath
            #end of ENAMETOOLONG.
        else:
            #We don't know, how to handle this error, but we report it in any case.
            retVal["failureWith"] = tmpPath + " or " + path
            #
        #end of except OSError.
    except RecursionError as er:
        #Don't cause even more recursion!
        bRecursion = True
        #
    finally:
        #In case exceptions occur before os.replace():
        #Try removing temp. file, if exists:
        try:
            if not bRecursion and os.path.exists(tmpPath):
                #LOGGER.debug("ATOMIC WRITE: deleting temp. file '%s'.", tmpPath)
                os.unlink(tmpPath)
                #LOGGER.debug("ATOMIC WRITE: deleted temp. file '%s'.", tmpPath)
                #
            elif not bRecursion:
                #LOGGER.debug("ATOMIC WRITE: already deleted temp. file '%s'.", tmpPath)
                pass
                #
            else:
                pass
                #
            #end of try.
        except OSError:
            pass
            #
        except RecursionError:
            #In an unlikely scenario, that we never overflowed the stack (and never set bRecursion) EXCEPT for here,
            #we still should like to report (un)successful atomic write as is,
            #without the recursion-handling reporting an incorrect failure with 'dir'.
            
            bRecursion = False
            #end of except.
        #end of finally.
        
    if bRecursion:
        #This is most likely caused by handling ENOENT during temp.-file-opening.
        #We make dirs, retry, but, before we can open a temp. file, someone deletes the dirs.
        #Thus we would recurse and overflow the stack.
        #An exception would be raised, and we'd end up here.
        #What would we do?
        #We'd fail the atomic write!
        
        retVal["unsuccessful"] = True
        retVal["info"] = dirDelMsg
        
        #We dare not call anything during recursion-handling (not even format strings).
        #We hope we were not recursing, when we obtained 'dir'.
        
        retVal["failureWith"] = dir #Surprise! This is the dir. we've prepared before 'try'-ing anything!
        #
    #LOGGER.debug("ATOMIC WRITE: ending.")
    
    return retVal
    #

def atomicWriteText(path, text, encoding = "utf-8", errors = "strict", newline = "\n", fsynchFile = True, fsynchDir = True):
    """
    Takes:
    path is a string path to the file to write to.
    text is a string to write.
    encoding is an encoding string to encode 'text' as binary data.
        Defaults to "utf-8".
    errors is a string controlling error-handling during 'text'-encoding.
        See str.encode().
        Defaults to 'strict'.
    newline is a string, indicating the desired newline the text should contain before encoding.
        Defaults to '\n'.
    fsynchFile is a boolean passed to atomicWriteBytes().
        Defaults to True.
    fsynchDir is a boolean passed to atomicWriteBytes().
        Defaults to True.
    Does:
    Writes text to path atomically.
    See atomicWriteBytes().
    This function will never write zipfiles, use atomicWriteBytes() for that!
    Returns:
    value returned by atomicWriteBytes().
    """
    
    if newline != "\n":
        text = text.replace("\n", newline)
        #
    
    data = text.encode(encoding, errors=errors)
    return atomicWriteBytes(path, data, fsynchFile=fsynchFile, fsynchDir=fsynchDir)
    #

def addWorldItem(root, mdl, parent=QModelIndex()):
    """
    Lists elements in a world model and create an OPML xml file.
    @param root: an Etree element
    @param mdl:  a worldModel
    @param parent: the parent index in the world model
    @return: root, to which sub element have been added
    """
    # List every row (every world item)
    for x in range(mdl.rowCount(parent)):

        # For each row, create an outline item.
        outline = ET.SubElement(root, "outline")
        for y in range(mdl.columnCount(parent)):

            val = mdl.data(mdl.index(x, y, parent))

            if not val:
                continue

            for w in World:
                if y == w.value:
                    outline.attrib[w.name] = val

            if mdl.hasChildren(mdl.index(x, y, parent)):
                addWorldItem(outline, mdl, mdl.index(x, y, parent))

    return root


def addPlotItem(root, mdl, parent=QModelIndex()):
    """
    Lists elements in a plot model and create an xml file.
    @param root: an Etree element
    @param mdl:  a plotModel
    @param parent: the parent index in the plot model
    @return: root, to which sub element have been added
    """

    # List every row (every plot item)
    for x in range(mdl.rowCount(parent)):

        # For each row, create an outline item.
        outline = ET.SubElement(root, "plot")
        for y in range(mdl.columnCount(parent)):

            index = mdl.index(x, y, parent)
            val = mdl.data(index)
            #
            # if not val:
            #     continue

            for w in Plot:
                if y == w.value and val:
                    outline.attrib[w.name] = val

            # List characters as attrib
            if y == Plot.characters:
                if mdl.hasChildren(index):
                    characters = []
                    for cX in range(mdl.rowCount(index)):
                        for cY in range(mdl.columnCount(index)):
                            cIndex = mdl.index(cX, cY, index)
                            characters.append(mdl.data(cIndex))
                    outline.attrib[Plot.characters.name] = ",".join(characters)

                elif Plot.characters.name in outline.attrib:
                    outline.attrib.pop(Plot.characters.name)

            # List resolution steps as sub items
            elif y == Plot.steps:
                if mdl.hasChildren(index):
                    for cX in range(mdl.rowCount(index)):
                        step = ET.SubElement(outline, "step")
                        for cY in range(mdl.columnCount(index)):
                            cIndex = mdl.index(cX, cY, index)
                            # If empty, returns None, which creates trouble later with lxml, so default to ""
                            val = mdl.data(cIndex) or ""

                            for w in PlotStep:
                                if cY == w.value and w.name:
                                    step.attrib[w.name] = val

                elif Plot.steps.name in outline.attrib:
                    outline.attrib.pop(Plot.steps.name)

    return root


def exportOutlineItem(root):
    """
    Takes an outline item, and returns three lists:
    1. of (`filename`, `content`), representing the whole tree of files to be written, in multimarkdown.
    2. of (`filename`, `filename`) listing files to be moved
    3. of `filename`, representing files to be removed.

    @param root: OutlineItem
    @return: [(str, str)], [(str, str)], [str]
    """

    files = []
    moves = []
    removes = []

    k = 0
    for child in root.children():
        spath = os.path.join(*outlineItemPath(child))

        k += 1

        # Has the item been renamed?
        lp = child._lastPath
        if lp and spath != lp:
            moves.append((lp, spath))
            LOGGER.debug("%s has been renamed (%s → %s)", child.title(), lp,  spath)
            LOGGER.debug(" → We mark for moving: %s", lp)

        # Updates item last's path
        child._lastPath = spath

        # Generating content
        if child.type() == "folder":
            fpath = os.path.join(spath, "folder.txt")
            content = outlineToMMD(child)
            files.append((fpath, content))

        elif child.type() == "md":
            content = outlineToMMD(child)
            files.append((spath, content))

        else:
            LOGGER.debug("Unknown type: %s", child.type())

        f, m, r = exportOutlineItem(child)
        files += f
        moves += m
        removes += r

    return files, moves, removes


def outlineItemPath(item):
    """
    Returns the outlineItem file path (like the path where it will be written on the disk). As a list of folder's
    name. To be joined by os.path.join.
    @param item: outlineItem
    @return: list of folder's names
    """
    # Root item
    if not item.parent():
        return ["outline"]
    else:
        # Count the number of siblings for padding '0'
        siblings = item.parent().childCount()

        # We check if multiple items have the same name
        # If so, we add "-ID" to their name
        siblingsNames = [s.title() for s in item.parent().children()]
        if siblingsNames.count(item.title()) > 1:
            title = "{}-{}".format(item.title(), item.ID())
        else:
            title = item.title()

        name = "{ID}-{name}{ext}".format(
            ID=str(item.row()).zfill(len(str(siblings))),
            name=slugify(title),
            ext="" if item.type() == "folder" else ".md"
        )
        return outlineItemPath(item.parent()) + [name]


def outlineToMMD(item):
    content = ""

    # We don't want to write some datas (computed)
    exclude = [Outline.wordCount, Outline.goal, Outline.goalPercentage, Outline.revisions, Outline.text]
    # We want to force some data even if they're empty
    force = [Outline.compile]

    for attrib in Outline:
        if attrib in exclude:
            continue
        val = item.data(attrib.value)
        if val or attrib in force:
            content += formatMetaData(attrib.name, str(val), 15)

    content += "\n\n"
    content += item.data(Outline.text)

    return content

########################################################################################################################
# LOAD
########################################################################################################################

def getSavingProgress(linesCache, pathToSavingProgressFile):
    statusForFile = dict()
    entries = []
    entry = []
    if pathToSavingProgressFile in linesCache:
        LOGGER.debug("Has cached statuses.")
        return linesCache[pathToSavingProgressFile]
        #
    else:
        LOGGER.debug("Has not cached statuses.")
        
        try:
            LOGGER.debug("Will try to open file '%s'.", pathToSavingProgressFile)
            with open(pathToSavingProgressFile, "rt") as spf:
                LOGGER.debug("Opened file '%s'.", pathToSavingProgressFile)
                allLines = spf.readlines()
                nLines = 0
                for line in allLines:
                    LOGGER.debug("line = '%s'.", line)
                    nLines += 1
                    if line == line.removesuffix("\r\n"):
                        #Failed to remove '\r\n', will try '\n'.
                        line = line.removesuffix("\n")
                        #
                    else:
                        line = line.removesuffix("\r\n")
                    LOGGER.debug("line = '%s'.", line)
                    if nLines % 2 == 1:
                        entry = []
                        entry.append(line)
                        entry.append("")
                    else:
                        entry[1] = line
                        entries.append(entry)
                        #
                    #end of for.
                LOGGER.debug("nLines = '%s'.", nLines)
                if nLines == 0:
                    entry = ["", ""]
                    entries.append(entry)
                    #
                elif nLines % 2 == 1:
                    entries.append(entry)
                    #
                #end of with.
            #end of try.
        except Exception as er:
            LOGGER.error(er)
            entry = ["", ""]
            entries.append(entry)
            #end of except.
        finally:
            pass
            #end of finally.
        for entry in entries:
            relpath = entry[0]
            status = entry[1]
            statusForFile[relpath] = status
            LOGGER.debug("relpath = '%s', status = '%s'.", relpath, status)
            #
        linesCache[pathToSavingProgressFile] = statusForFile
        return linesCache[pathToSavingProgressFile]
        #end of else not in cache.
    #

def loadProject(project, zip=None):
    """
    Loads a project.
    @param project: the filename of the project to open.
    @param zip: whether the project is a zipped or not.
    @return: an array of errors, empty if None.
    """

    mw = mainWindow()
    errors = list()
    filesWithPermissionErrors = list()
    savingProgressCache = dict()
    statusForFile = dict()

    ####################################################################################################################
    # Read and store everything in a dict

    LOGGER.debug("Loading {} ({})".format(project, "zip" if zip else "folder"))
    if zip:
        files = loadFilesFromZip(project)

        # Decode files
        for f in files:
            if f[-4:] not in [".xml", "opml"]:
                files[f] = files[f].decode("utf-8")

    else:
        #Not zip.
        
        # Project path
        dir = os.path.dirname(project)
        
        # Folder containing file: name of the project file (without .msk extension)
        folder = os.path.splitext(os.path.basename(project))[0]
        
        # The full path towards the folder containing files
        path = os.path.join(dir, folder, "")
        
        savingProgressKey = os.path.join(path, cstSavingProgressFileName)
        
        files = {}
        
        LOGGER.debug("Will walk path '%s'.", path)
        
        for dirpath, dirnames, filenames in os.walk(path):
            LOGGER.debug("dirpath = '%s'.", dirpath)
            #'p' is rel. to the project folder.
            p = dirpath.replace(path, "")
            LOGGER.debug("p = '%s'.", p)
            
            # Skip directories that begin with a period
            if p[:1] == ".":
                continue
            #skip if the basedir of the file starts with an .
            if os.path.basename(p)[:1] == ".":
                continue
                
            for f in filenames:
                LOGGER.debug("f in filenames = '%s'.", f)
                
                # Skip filenames that begin with a period
                if f[:1] == ".":
                    continue
                    
                #In case there was a crash:
                #attempt restoring files.
                
                fullPath = os.path.join(path, p, f)
                relpath = os.path.join(p, f)
                LOGGER.debug("relpath = '%s'.", relpath)
                
                #Ignore temp. files:
                if os.path.splitext(fullPath)[1] == cstTmpFileSuf:
                    continue
                #If currently examined file has a corresponding temp. file, we may want to restore from it:
                if os.path.exists(fullPath + cstTmpFileSuf):
                    LOGGER.debug("Found a possible back-up for '%s'.", fullPath)
                    #Check with cstSavingProgressFileName:
                    LOGGER.debug("Retrieving statuses from '%s'.", savingProgressKey)
                    statusForFile = getSavingProgress(savingProgressCache, savingProgressKey)
                    LOGGER.debug("Retrieved statuses.")
                    if relpath in statusForFile:
                        status = statusForFile[relpath]
                        LOGGER.debug("File '%s' has status '%s'.", relpath, status)
                        
                        if status == SavingProgress.SAVED:
                            #The file was saved successfully, this temp. file is not needed.
                            #Maybe, delete it?
                            LOGGER.debug("Back-up obsolete.")
                            #
                        elif status == SavingProgress.SAVED_TMP:
                            #The contents made it into temp. file, but not into the actual file.
                            #Restore:
                            try:
                                LOGGER.debug("File '%s' was not saved properly, will restore from back-up.", relpath)
                                os.replace(fullPath + cstTmpFileSuf, fullPath)
                                LOGGER.debug("Successfully restored file '%s'.", relpath)
                                #
                            except:
                                #Should check for FileNotFoundError and PermissionError!
                                LOGGER.error("Cannot restore file '%s' from back-up!", relpath)
                                #
                            #
                        else:
                            #The contents didn't make it to a temp. file.
                            #Unsaved changes have been lost...
                            #Warn user about it?
                            LOGGER.warning("Unsaved changes to file '%s' have been lost...", relpath)
                            #
                        #
                    else:
                        #The saving progress file has nothing to report.
                        #This file is probably good, ignore the temp. file.
                        LOGGER.debug("File '%s' is probably good in any case, will ignore the irrelevant back-up.", relpath)
                        #
                    #end of if temp. file exists.
                # mode = "r" + ("b" if f[-4:] in [".xml", "opml"] else "")
                if f[-4:] in [".xml", "opml"]:
                    with open(fullPath, "rb") as fo:
                        LOGGER.debug("Joining of p and f is '%s'.", relpath)
                        LOGGER.debug("Will use it as a key.")
                        
                        files[relpath] = fo.read()
                else:
                    try:
                        #filename = os.path.join(dirpath, f)
                        with open(fullPath, 'rt', encoding="utf8") as fo:
                            LOGGER.debug("Joining of p and f is '%s'.", relpath)
                            LOGGER.debug("Will use it as a key.")
                            files[relpath] = fo.read()
                            
                    except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError) as e:
                         LOGGER.error("Ignore file " + fullPath + " because of the error: " + e.reason)
                         
                    except PermissionError as e:
                        LOGGER.error("Cannot open file " + fullPath + ": " + e.strerror)
                        errors.append(fo)
                        filesWithPermissionErrors.append(fullPath)
                        
        #end of for.
        
        LOGGER.debug("Have walked path '%s'.", path)
        
        # Saves to cache (only if we loaded from disk and not zip)
        global cache
        cache = files
        
        # FIXME: watch directory for changes
        
    # Sort files by keys
    files = OrderedDict(sorted(files.items()))
    
    ####################################################################################################################
    # Settings

    if "settings.txt" in files:
        settings.load(files["settings.txt"], fromString=True, protocol=0)
    else:
        errors.append("settings.txt")

    # Just to be sure
    settings.saveToZip = True if zip else False
    settings.defaultTextType = "md"

    ####################################################################################################################
    # Labels

    mdl = mw.mdlLabels
    mdl.appendRow(QStandardItem(""))  # Empty = No labels
    if "labels.txt" in files:
        LOGGER.debug("Reading labels:")
        for s in files["labels.txt"].split("\n"):
            if not s:
                continue

            m = re.search(r"^(.*?):\s*(.*)$", s)
            txt = m.group(1)
            col = m.group(2)
            LOGGER.debug("* Add status: {} ({})".format(txt, col))
            icon = iconFromColorString(col)
            mdl.appendRow(QStandardItem(icon, txt))

    else:
        errors.append("labels.txt")

    ####################################################################################################################
    # Status

    mdl = mw.mdlStatus
    mdl.appendRow(QStandardItem(""))  # Empty = No status
    if "status.txt" in files:
        LOGGER.debug("Reading status:")
        for s in files["status.txt"].split("\n"):
            if not s:
                continue
            LOGGER.debug("* Add status: %s", s)
            mdl.appendRow(QStandardItem(s))
    else:
        errors.append("status.txt")

    ####################################################################################################################
    # Infos

    mdl = mw.mdlFlatData
    if "infos.txt" in files:
        md, body = parseMMDFile(files["infos.txt"], asDict=True)

        row = []
        for name in ["Title", "Subtitle", "Serie", "Volume", "Genre", "License", "Author", "Email"]:
            row.append(QStandardItem(md.get(name, "")))

        mdl.appendRow(row)

    else:
        errors.append("infos.txt")

    ####################################################################################################################
    # Summary

    mdl = mw.mdlFlatData
    if "summary.txt" in files:
        md, body = parseMMDFile(files["summary.txt"], asDict=True)

        row = []
        for name in ["Situation", "Sentence", "Paragraph", "Page", "Full"]:
            row.append(QStandardItem(md.get(name, "")))

        mdl.appendRow(row)

    else:
        errors.append("summary.txt")

    ####################################################################################################################
    # Plots

    mdl = mw.mdlPlots
    if "plots.xml" in files:
        LOGGER.debug("Reading plots:")
        # xml = bytearray(files["plots.xml"], "utf-8")
        root = ET.fromstring(files["plots.xml"])

        for plot in root:
            # Create row
            row = getStandardItemRowFromXMLEnum(plot, Plot)

            # Log
            LOGGER.debug("* Add plot: %s", row[0].text())

            # Characters
            if row[Plot.characters].text():
                IDs = row[Plot.characters].text().split(",")
                item = QStandardItem()
                for ID in IDs:
                    item.appendRow(QStandardItem(ID.strip()))
                row[Plot.characters] = item

            # Subplots
            for step in plot:
                row[Plot.steps].appendRow(
                    getStandardItemRowFromXMLEnum(step, PlotStep)
                )

            # Add row to the model
            mdl.appendRow(row)

    else:
        errors.append("plots.xml")

    ####################################################################################################################
    # World

    mdl = mw.mdlWorld
    if "world.opml" in files:
        LOGGER.debug("Reading World:")
        # xml = bytearray(files["plots.xml"], "utf-8")
        root = ET.fromstring(files["world.opml"])
        body = root.find("body")

        for outline in body:
            row = getOutlineItem(outline, World)
            mdl.appendRow(row)

    else:
        errors.append("world.opml")

    ####################################################################################################################
    # Characters

    mdl = mw.mdlCharacter
    LOGGER.debug("Reading Characters:")
    for f in [f for f in files if "characters" in f]:
        md, body = parseMMDFile(files[f])
        c = mdl.addCharacter()
        c.lastPath = f

        color = False
        for desc, val in md:

            # Base infos
            if desc in characterMap.values():
                key = [key for key, value in characterMap.items() if value == desc][0]
                index = c.index(key.value)
                mdl.setData(index, val)

            # Character color
            elif desc == "Color" and not color:
                c.setColor(QColor(val))
                # We remember the first time we found "Color": it is the icon color.
                # If "Color" comes a second time, it is a Character's info.
                color = True

            # Character's infos
            else:
                c.infos.append(CharacterInfo(c, desc, val))

        LOGGER.debug("* Adds {} ({})".format(c.name(), c.ID()))

    ####################################################################################################################
    # Texts
    # We read outline form the outline folder. If revisions are saved, then there's also a revisions.xml which contains
    # everything, but the outline folder takes precedence (in cases it's been edited outside of manuskript.

    mdl = mw.mdlOutline
    LOGGER.debug("Reading outline:")
    paths = [f for f in files if "outline" in f]
    outline = OrderedDict()

    # We create a structure of imbricated OrderedDict to store the whole tree.
    for f in paths:
        split = f.split(os.path.sep)[1:]
        # LOGGER.debug("* %s", split)

        last = ""
        parent = outline
        parentLastPath = "outline"
        for i in split:
            if last:
                parent = parent[last]
                parentLastPath = os.path.join(parentLastPath, last)
            last = i

            if not i in parent:
                # If not last item, then it is a folder
                if i != split[-1]:
                    parent[i] = OrderedDict()

                # If file, we store it
                else:
                    parent[i] = files[f]

                # We store f to add it later as lastPath
                parent[i + ":lastPath"] = os.path.join(parentLastPath, i)



    # We now just have to recursively add items.
    addTextItems(mdl, outline)

    # Adds revisions
    if "revisions.xml" in files:
        root = ET.fromstring(files["revisions.xml"], parser=_parser)
        appendRevisions(mdl, root)

    # Check IDS
    mdl.rootItem.checkIDs()

    if len(filesWithPermissionErrors) > 0:
        dlg = ListDialog(mw)
        dlg.setModal(True)
        dlg.setWindowTitle(dlg.tr("Files not loaded"))
        dlg.label.setText(dlg.tr("The following files were not loaded and appear to be open in another program"))
        for f in filesWithPermissionErrors:
            QListWidgetItem(f, dlg.listWidget)
        dlg.open()

    return errors


def addTextItems(mdl, odict, parent=None):
    """
    Adds a text / outline items from an OrderedDict.
    @param mdl: model to add to
    @param odict: OrderedDict
    @return: nothing
    """
    if parent is None:
        parent = mdl.rootItem

    for k in odict:

        # In case k is a folder:
        if (type(odict[k]) == OrderedDict) and ("folder.txt" in odict[k]):

            # Adds folder
            LOGGER.debug("{}* Adds {} to {} (folder)".format("  " * parent.level(), k, parent.title()))
            item = outlineFromMMD(odict[k]["folder.txt"], parent=parent)
            item._lastPath = odict[k + ":lastPath"]

            # Read content
            addTextItems(mdl, odict[k], parent=item)

        if (":lastPath" in k) or (k == "folder.txt"):
            continue

        # k is not a folder
        if type(odict[k]) == str:
            try:
                LOGGER.debug("{}* Adds {} to {} (file)".format("  " * parent.level(), k, parent.title()))
                item = outlineFromMMD(odict[k], parent=parent)
                item._lastPath = odict[k + ":lastPath"]
            except KeyError:
                LOGGER.error(f"Failed to add file {k}")
        else:
            LOGGER.debug(f"Strange things in file {k}")


def outlineFromMMD(text, parent):
    """
    Creates outlineItem from multimarkdown file.
    @param text: content of the file
    @param parent: appends item to parent (outlineItem)
    @return: outlineItem
    """

    md, body = parseMMDFile(text, asDict=True)

    # Assign ID on creation, to avoid generating a new ID for this object
    item = outlineItem(parent=parent, ID=md.pop('ID'))

    # Store metadata
    for k in md:
        if k in Outline.__members__:
            item.setData(Outline.__members__[k], str(md[k]))

    # Store body
    item.setData(Outline.text, str(body))

    # Set file format to "md"
    # (Old version of manuskript had different file formats: text, t2t, html and md)
    # If file format is html, convert to plain text:
    if item.type() == "html":
        item.setData(Outline.text, HTML2PlainText(body))
    if item.type() in ["txt", "t2t", "html"]:
        item.setData(Outline.type, "md")

    return item


def appendRevisions(mdl, root):
    """
    Parse etree item to find outlineItem's with revisions, and adds them to model `mdl`.
    @param mdl: outlineModel
    @param root: etree
    @return: nothing
    """
    for child in root:
        # Recursively go through items
        if child.tag == "outlineItem":
            appendRevisions(mdl, child)

        # Revision found.
        elif child.tag == "revision":
            # Get root's ID
            ID = root.attrib["ID"]
            if not ID:
                LOGGER.debug("* Serious problem: no ID!")
                LOGGER.error("Revision has no ID associated!")
                continue

            # Find outline item in model
            item = mdl.getItemByID(ID)
            if not item:
                LOGGER.debug("* Error: no item whose ID is %s", ID)
                LOGGER.error("Could not identify the item matching the revision ID.")
                continue

            # Store revision
            LOGGER.debug("* Appends revision ({}) to {}".format(child.attrib["timestamp"], item.title()))
            item.appendRevision(child.attrib["timestamp"], child.attrib["text"])


def getOutlineItem(item, enum):
    """
    Reads outline items from an opml file. Returns a row of QStandardItem, easy to add to a QStandardItemModel.
    @param item: etree item
    @param enum: enum to read keys from
    @return: [QStandardItem]
    """
    row = getStandardItemRowFromXMLEnum(item, enum)
    LOGGER.debug("* Add worldItem: %s", row[0].text())
    for child in item:
        sub = getOutlineItem(child, enum)
        row[0].appendRow(sub)

    return row


def getStandardItemRowFromXMLEnum(item, enum):
    """
    Reads and etree item and creates a row of QStandardItems by cross-referencing an enum.
    Returns a list of QStandardItems that can be added to a QStandardItemModel by appendRow.
    @param item: the etree item
    @param enum: the enum
    @return: list of QStandardItems
    """
    row = []
    for i in range(len(enum)):
        row.append(QStandardItem(""))

    for name in item.attrib:
        if name in enum.__members__:
            row[enum[name].value] = QStandardItem(item.attrib[name])
    return row

def parseMMDFile(text, asDict=False):
    """
    Takes the content of a MultiMarkDown file (str) and returns:
    1. A list containing metadatas: (description, value) if asDict is False.
       If asDict is True, returns metadatas as an OrderedDict. Be aware that if multiple metadatas have the same description
       (which is stupid, but hey), they will be lost except the last one.
    2. The body of the file
    @param text: the content of the file
    @return: (list, str) or (OrderedDict, str)
    """
    md = []
    mdd = OrderedDict()
    body = []
    descr = ""
    val = ""
    inBody = False
    for s in text.split("\n"):
        if not inBody:
            m = re.match(r"^([^\s].*?):\s*(.*)$", s)
            if m:
                # Commit last metadata
                if descr:
                    if descr == "None":
                        descr = ""
                    md.append((descr, val))
                    mdd[descr] = val
                descr = ""
                val = ""

                # Store new values
                descr = m.group(1)
                val = m.group(2)

            elif s[:4] == "    ":
                val += "\n" + s.strip()

            elif s == "":
                # End of metadatas
                inBody = True

                # Commit last metadata
                if descr:
                    if descr == "None":
                        descr = ""
                    md.append((descr, val))
                    mdd[descr] = val

        else:
            body.append(s)

    # We remove the second empty line (since we save with two empty lines)
    if body and body[0] == "":
        body = body[1:]

    body = "\n".join(body)

    if not asDict:
        return md, body
    else:
        return mdd, body
