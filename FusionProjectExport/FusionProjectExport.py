import json
import re
import tempfile
import threading
import traceback
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import adsk
import adsk.core
import adsk.drawing
import adsk.fusion


COMMAND_ID = "FusionProjectExport_Settings_5b8ed123"
EXPORT_EVENT_ID = "FusionProjectExport_Start_5b8ed123"
FORMATS = {
    "f3d": "Fusion designs (.f3d)",
    "step": "Linked assemblies (.step)",
    "pdf": "Drawings (.pdf)",
    "uploads": "Uploaded files (original format)",
}
_dialog = None


@dataclass(frozen=True)
class ExportSettings:
    destination: Path
    projects_by_hub: tuple
    formats: frozenset
    skip_existing: bool = False
    step_exclusions: frozenset = frozenset()
    selected_files: frozenset | None = None
    suppress_open_warnings: bool = False


def safe_name(name):
    """Make one portable path component from a Fusion name."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    name = name[:72].rstrip(" .") or "_"
    if re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]",
                    name.split(".")[0].rstrip().upper()):
        name = "_" + name
    return name


def available_path(parent, name, extension="", occupied=None):
    if occupied is None:
        occupied = {entry.name.casefold() for entry in parent.iterdir()}
    candidate = name + extension
    index = 2
    while candidate.casefold() in occupied or (parent / candidate).exists():
        candidate = f"{name} ({index}){extension}"
        index += 1
    return parent / candidate


def items(collection):
    for index in range(collection.count):
        yield collection.item(index)


def file_category(file, extension):
    if extension == "f2d":
        return "pdf"
    if extension in {"f3d", "f3z"}:
        return "step" if extension == "f3z" or file.hasChildReferences else "f3d"
    return "uploads"


def previous_exports(destination, current_run):
    """Index successful outputs recorded by earlier runs in this destination."""
    outputs = {}
    for run_folder in sorted(destination.glob("Fusion Export *"), reverse=True):
        if run_folder == current_run or run_folder.is_symlink():
            continue
        try:
            with (run_folder / "export-report.jsonl").open(encoding="utf-8") as report:
                for line in report:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(row, dict) or row.get("status") not in {
                        "exported", "exported_with_limitations"
                    }:
                        continue
                    url, output = row.get("fusion_web_url"), row.get("output")
                    if not isinstance(url, str) or not url or not isinstance(output, str):
                        continue
                    try:
                        path = (run_folder / output).resolve()
                        if path.is_relative_to(run_folder.resolve()) and path.is_file() and path.stat().st_size:
                            outputs.setdefault((url, path.suffix.casefold()), path)
                    except (OSError, RuntimeError, ValueError):
                        continue
        except (OSError, UnicodeError):
            continue
    return outputs


class ProjectExport:
    def __init__(self, app, progress, root, report, settings):
        self.app = app
        self.progress = progress
        self.root = root
        self.report = report
        self.settings = settings
        self.counts = Counter()
        self.existing = previous_exports(root.parent, root) if settings.skip_existing else {}

    def record(self, status, source, detail="", target=None, url=None):
        row = {"status": status, "source": source, "detail": detail}
        if target is not None:
            row["output"] = target.relative_to(self.root).as_posix()
        if url:
            row["fusion_web_url"] = url
        self.report.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.report.flush()
        self.counts[status] += 1

    def cancelled(self):
        adsk.doEvents()
        return self.progress.wasCancelled

    def show_stage(self, stage, source, project_status):
        self.progress.message = f"{project_status}\n{stage}: {source}"
        self.record("processing", source, stage)
        adsk.doEvents()

    def export_file(self, file, parent, source, project_status, occupied):
        target = None
        url = None
        try:
            file = file.latestVersion or file
            url = file.fusionWebURL
            extension = file.fileExtension.lower().lstrip(".")
            name = file.name
            if extension and name.lower().endswith("." + extension):
                name = name[:-(len(extension) + 1)]

            category = file_category(file, extension)
            suffix = f".{category}"
            if category == "uploads":
                suffix = "." + safe_name(extension) if extension else ""
            detail = {
                "pdf": "Drawing sheets only. Use Fusion web to export an editable archive.",
                "step": "Assembly geometry only. Export F3Z in Fusion to preserve links.",
            }.get(category, "")

            if category not in self.settings.formats:
                self.record("skipped", source, f"{FORMATS[category]} disabled in settings.", url=url)
                return
            if category == "step" and source in self.settings.step_exclusions:
                self.record("skipped", source, "Assembly is excluded from STEP export.", url=url)
                return
            selected = self.settings.selected_files
            if selected is not None and (file.id, category) not in selected:
                self.record("skipped", source, "File was not selected in the export tree.", url=url)
                return

            existing = self.existing.get((url, suffix.casefold()))
            if existing is not None and existing.is_file() and existing.stat().st_size:
                self.record("already_exists", source, f"Previous output: {existing}", url=url)
                return

            target = available_path(parent, safe_name(name), suffix, occupied)
            # Publish the output only after Fusion reports success and writes the file.
            with tempfile.TemporaryDirectory(prefix="_export-", dir=parent) as staging:
                pending = Path(staging) / target.name
                if extension in {"f3d", "f3z", "f2d"}:
                    if not self.export_document(file, pending, source, project_status):
                        return
                else:
                    self.show_stage("Downloading upload", source, project_status)
                    if self.progress.wasCancelled:
                        return
                    if not file.download(str(pending), None):
                        raise RuntimeError("Fusion declined the download for this file type.")
                if not pending.is_file() or pending.stat().st_size == 0:
                    raise RuntimeError("Fusion did not write the expected output file.")
                pending.rename(target)
                occupied.add(target.name.casefold())
        except Exception as error:
            self.record("failed", source, str(error), url=url)
        else:
            status = "exported_with_limitations" if detail else "exported"
            self.record(status, source, detail, target, url)

    def open_document(self, documents, file, visible):
        if not self.settings.suppress_open_warnings:
            return documents.open(file, visible)

        preferences = self.app.preferences.generalPreferences
        show_warnings = preferences.areInCommandErrorsAndWarningsShown
        try:
            if show_warnings:
                preferences.areInCommandErrorsAndWarningsShown = False
            return documents.open(file, visible)
        finally:
            if show_warnings:
                preferences.areInCommandErrorsAndWarningsShown = show_warnings

    def export_document(self, file, target, source, project_status):
        documents = self.app.documents
        existing = None
        for document in items(documents):
            origin = document.dataFile
            if origin and origin.id == file.id:
                if document.isModified:
                    raise RuntimeError("This document has unsaved changes. Save it and rerun.")
                if origin.versionNumber == file.versionNumber:
                    existing = document

        if existing is None:
            self.show_stage("Opening design or drawing", source, project_status)
            if self.progress.wasCancelled:
                return False
        try:
            document = existing or self.open_document(documents, file, target.suffix == ".pdf")
        except Exception as error:
            raise RuntimeError(f"Fusion could not open the saved document: {error}") from error
        if not document:
            raise RuntimeError("Fusion could not open the saved document.")
        try:
            self.show_stage(f"Exporting {target.suffix[1:].upper()}", source, project_status)
            if self.progress.wasCancelled:
                return False
            if target.suffix == ".pdf":
                drawing = adsk.drawing.DrawingDocument.cast(document)
                if not drawing:
                    raise RuntimeError("No drawing product was available.")
                manager = drawing.drawing.exportManager
                options = manager.createPDFExportOptions(str(target))
                if options:
                    options.sheetsToExport = adsk.drawing.PDFSheetsExport.AllPDFSheetsExport
                    options.openPDF = False
            else:
                fusion_document = adsk.fusion.FusionDocument.cast(document)
                design = fusion_document.design if fusion_document else None
                if not design:
                    raise RuntimeError("No design product was available.")
                manager = design.exportManager
                if target.suffix == ".step":
                    options = manager.createSTEPExportOptions(str(target))
                else:
                    options = manager.createFusionArchiveExportOptions(str(target))
            if not options or not manager.execute(options):
                raise RuntimeError("Fusion rejected the export.")
        finally:
            if existing is None:
                document.close(False)
        return True

    def export_folder(self, folder, destination, source, project_status):
        self.show_stage("Listing folder", source, project_status)
        if self.progress.wasCancelled:
            return
        occupied = {entry.name.casefold() for entry in destination.iterdir()}
        try:
            for file in items(folder.dataFiles):
                if self.cancelled():
                    return
                try:
                    file_source = f"{source}/{file.name}"
                except Exception as error:
                    self.record("failed", source, f"Could not read a file name: {error}")
                    continue
                self.progress.message = f"{project_status}\n{file_source}"
                if self.cancelled():
                    return
                self.export_file(file, destination, file_source, project_status, occupied)
        except Exception as error:
            self.record("failed", source, f"Could not list files in this folder: {error}")
        if self.cancelled():
            return
        for child in items(folder.dataFolders):
            if self.cancelled():
                return
            child_source = f"{source}/{child.name}"
            try:
                child_target = available_path(destination, safe_name(child.name), occupied=occupied)
                child_target.mkdir()
                occupied.add(child_target.name.casefold())
                self.export_folder(child, child_target, child_source, project_status)
            except Exception as error:
                self.record("failed", child_source, str(error))

    def export_all(self, total_projects):
        processed = 0
        for hub_name, projects in self.settings.projects_by_hub:
            if self.cancelled():
                return
            try:
                hub_target = available_path(self.root, safe_name(hub_name))
                hub_target.mkdir()
            except Exception as error:
                self.record("failed", hub_name, str(error))
                processed += len(projects)
                self.progress.progressValue = processed
                continue
            for project in projects:
                source = hub_name
                try:
                    source = f"{hub_name}/{project.name}"
                    project_status = f"Project {processed + 1} of {total_projects}: {source}"
                    self.progress.message = project_status
                    if self.cancelled():
                        return
                    destination = available_path(hub_target, safe_name(project.name))
                    destination.mkdir()
                    self.counts["projects"] += 1
                    self.export_folder(project.rootFolder, destination, source, project_status)
                except Exception as error:
                    self.record("failed", source, str(error))
                if self.cancelled():
                    return
                processed += 1
                self.progress.progressValue = processed


def export_projects(app, settings):
    ui = app.userInterface
    progress = None
    try:
        if app.isOffLine:
            ui.messageBox("Connect Fusion to the internet before exporting projects.")
            return
        label = datetime.now().strftime("Fusion Export %Y-%m-%d %H%M%S")
        root = Path(tempfile.mkdtemp(prefix=label + " ", dir=settings.destination))
        report_path = root / "export-report.jsonl"
        progress = ui.createProgressDialog()
        progress.isCancelButtonShown = True
        total_projects = sum(len(projects) for _, projects in settings.projects_by_hub)
        progress.show("Fusion Project Export", "Preparing selected projects…", 0, max(1, total_projects))
        adsk.doEvents()
        with report_path.open("w", encoding="utf-8") as report:
            exporter = ProjectExport(app, progress, root, report, settings)
            exporter.export_all(total_projects)
            cancelled = progress.wasCancelled
            report.write(json.dumps({
                "status": "cancelled" if cancelled else "finished",
                "counts": dict(exporter.counts),
            }) + "\n")
        progress.hide()
        progress = None
        counts = exporter.counts
        if cancelled:
            ui.statusMessage = f"Fusion export cancelled. Report: {report_path}"
            return
        state = "Export finished."
        if not counts["projects"]:
            state = "No accessible projects were opened."
        ui.messageBox(
            f"{state}\n\n"
            f"Project folders created: {counts['projects']}\n"
            f"Files exported: {counts['exported'] + counts['exported_with_limitations']}\n"
            f"Files exported as STEP or PDF fallbacks: {counts['exported_with_limitations']}\n"
            f"Files skipped by settings: {counts['skipped']}\n"
            f"Files skipped because an export already exists: {counts['already_exists']}\n"
            f"File or folder errors: {counts['failed']}\n\n"
            f"Output: {root}\nReport: {report_path}"
        )
    except Exception:
        ui.messageBox("Fusion Project Export stopped.\n\n" + traceback.format_exc())
    finally:
        if progress:
            progress.hide()


class CommandCreated(adsk.core.CommandCreatedEventHandler):
    def __init__(self, dialog):
        super().__init__()
        self.dialog = dialog

    def notify(self, args):
        try:
            self.dialog.create_inputs(args.command)
        except Exception:
            self.dialog.ui.messageBox(traceback.format_exc())
            adsk.terminate()


class SettingsChanged(adsk.core.InputChangedEventHandler):
    def __init__(self, dialog):
        super().__init__()
        self.dialog = dialog

    def notify(self, args):
        try:
            input_id = args.input.id
            if input_id == "browse":
                self.dialog.browse()
            elif input_id == "load_file_tree":
                self.dialog.load_file_tree()
            elif input_id in FORMATS:
                self.dialog.update_tree_filters()
            elif input_id == "scope":
                self.dialog.update_scope()
            elif input_id in {"select_all_projects", "clear_projects"}:
                self.dialog.check_projects(input_id == "select_all_projects")
        except Exception:
            self.dialog.ui.messageBox(traceback.format_exc())


class FileTreeChanged(adsk.core.HTMLEventHandler):
    def __init__(self, dialog):
        super().__init__()
        self.dialog = dialog

    def notify(self, args):
        if args.action != "fileSelection" or args.browserCommandInput.id != "file_tree":
            return
        data = json.loads(args.data)
        if data["revision"] != self.dialog.tree_revision:
            return
        key = (data["id"], data["category"])
        if key in self.dialog.tree_keys:
            if data["checked"]:
                self.dialog.tree_selection.add(key)
            else:
                self.dialog.tree_selection.discard(key)


class ValidateSettings(adsk.core.ValidateInputsEventHandler):
    def __init__(self, dialog):
        super().__init__()
        self.dialog = dialog

    def notify(self, args):
        args.areInputsValid = self.dialog.read_settings() is not None


class CommandAction(adsk.core.CommandEventHandler):
    def __init__(self, action):
        super().__init__()
        self.action = action

    def notify(self, args):
        self.action(args)


class StartExport(adsk.core.CustomEventHandler):
    def __init__(self, dialog):
        super().__init__()
        self.dialog = dialog

    def notify(self, args):
        if self.dialog.dispatch_done.is_set():
            return
        self.dialog.dispatch_done.set()
        settings = self.dialog.settings
        self.dialog.settings = None
        try:
            if settings is not None:
                export_projects(self.dialog.app, settings)
        finally:
            adsk.terminate()


class ExportDialog:
    def __init__(self, app, hubs):
        self.app = app
        self.ui = app.userInterface
        self.hubs = hubs
        self.handlers = []
        self.definition = None
        self.export_event = None
        self.tree_revision = None
        self.tree_projects = None
        self.tree_keys = set()
        self.tree_selection = set()
        self.scanning_tree = False
        self.export_event_id = f"{EXPORT_EVENT_ID}_{uuid4().hex}"
        self.dispatch_done = threading.Event()
        self.settings = None

    def connect(self, event, handler):
        if not event.add(handler):
            raise RuntimeError("Fusion could not connect an export dialog event.")
        self.handlers.append((event, handler))

    def show(self):
        self.export_event = self.app.registerCustomEvent(self.export_event_id)
        self.connect(self.export_event, StartExport(self))
        self.definition = self.ui.commandDefinitions.addButtonDefinition(
            COMMAND_ID, "Fusion Project Export", "Choose which projects and files to export."
        )
        self.connect(self.definition.commandCreated, CommandCreated(self))
        adsk.autoTerminate(False)
        if not self.definition.execute():
            raise RuntimeError("Fusion could not open the export settings dialog.")

    def create_inputs(self, command):
        command.okButtonText = "Export"
        command.isExecutedWhenPreEmpted = False
        command.setDialogInitialSize(625, 790)
        inputs = command.commandInputs

        self.destination = inputs.addStringValueInput("destination", "Destination", "")
        self.destination.tooltip = "Enter an existing folder or choose one with Browse."
        browse = inputs.addBoolValueInput("browse", "Browse…", False, "", False)
        browse.isFullWidth = True
        self.scope = inputs.addDropDownCommandInput(
            "scope", "Hub", adsk.core.DropDownStyles.TextListDropDownStyle
        )
        self.scope.listItems.add("All accessible hubs", True, "")
        projects_group = inputs.addGroupCommandInput("projects", "Projects")
        projects_group.isExpanded = True
        project_inputs = projects_group.children
        self.project_lists = []
        self.project_choices = []
        for index, (hub_name, projects) in enumerate(self.hubs):
            self.scope.listItems.add(hub_name, False, "")
            checklist = project_inputs.addDropDownCommandInput(
                f"projects_{index}", hub_name, adsk.core.DropDownStyles.CheckBoxDropDownStyle
            )
            checklist.tooltip = "Open to check or uncheck individual projects."
            choices = [(checklist.listItems.add(project.name, True, ""), project)
                       for project in projects]
            self.project_lists.append(checklist)
            self.project_choices.append(choices)
        for key, label in (
            ("select_all_projects", "Select all projects"), ("clear_projects", "Clear projects")
        ):
            button = project_inputs.addBoolValueInput(key, label, False, "", False)
            button.isFullWidth = True

        formats = inputs.addGroupCommandInput("formats", "Include")
        formats.isExpanded = True
        self.format_inputs = {
            key: formats.children.addBoolValueInput(key, label, True, "", True)
            for key, label in FORMATS.items()
        }
        self.format_inputs["step"].tooltip = "Exports geometry for designs with external references."
        self.format_inputs["f3d"].tooltip = (
            "Exports saved part, assembly, and hybrid designs without external references "
            "from the project root and nested folders."
        )
        self.format_inputs["pdf"].tooltip = "Exports all drawing sheets to one PDF per drawing."
        self.skip_existing = inputs.addBoolValueInput(
            "skip_existing", "Skip existing exports", True, "", False
        )
        self.skip_existing.tooltip = (
            "Reuse matching files recorded by earlier runs in this destination. "
            "This does not check whether the source version changed."
        )
        self.suppress_open_warnings = inputs.addBoolValueInput(
            "suppress_open_warnings", "Suppress open warnings", True, "", False
        )
        self.suppress_open_warnings.tooltip = (
            "Temporarily hide Fusion's in-command warnings and errors while opening documents."
        )
        self.step_exclusions = inputs.addTextBoxCommandInput(
            "step_exclusions", "Exclude STEP paths", "", 3, False
        )
        self.step_exclusions.tooltip = "Paste full Fusion source paths from the export report, one per line."
        tree_group = inputs.addGroupCommandInput("file_selection", "Choose individual files")
        tree_group.isExpanded = True
        tree_inputs = tree_group.children
        load = tree_inputs.addBoolValueInput("load_file_tree", "Load file tree", False, "", False)
        load.isFullWidth = True
        page = Path(__file__).resolve().with_name("file_tree.html")
        self.file_tree = tree_inputs.addBrowserCommandInput("file_tree", "", page.as_uri(), 220, 420)
        self.file_tree.isFullWidth = True
        self.connect(command.incomingFromHTML, FileTreeChanged(self))
        self.connect(command.inputChanged, SettingsChanged(self))
        self.connect(command.validateInputs, ValidateSettings(self))
        self.connect(command.execute, CommandAction(self.confirm))
        self.connect(command.destroy, CommandAction(self.finished))

    def destination_path(self):
        value = self.destination.value.strip()
        try:
            if value:
                path = Path(value).expanduser()
                if path.is_absolute() and path.is_dir():
                    return path
        except (OSError, RuntimeError, ValueError):
            pass
        return None

    def browse(self):
        picker = self.ui.createFolderDialog()
        picker.title = "Choose a destination for the Fusion export"
        current = self.destination_path()
        if current is not None:
            picker.initialDirectory = str(current)
        if picker.showDialog() == adsk.core.DialogResults.DialogOK:
            self.destination.value = picker.folder

    def scoped_indexes(self):
        selected = self.scope.selectedItem
        if selected is None:
            return ()
        return range(len(self.hubs)) if selected.index == 0 else (selected.index - 1,)

    def update_scope(self):
        visible = set(self.scoped_indexes())
        for index, checklist in enumerate(self.project_lists):
            checklist.isVisible = index in visible

    def check_projects(self, checked):
        for index in self.scoped_indexes():
            for item, _ in self.project_choices[index]:
                item.isSelected = checked

    def checked_formats(self):
        return frozenset(key for key, option in self.format_inputs.items() if option.value)

    def checked_projects(self):
        projects_by_hub = []
        for index in self.scoped_indexes():
            hub_name, _ = self.hubs[index]
            selected = tuple(project for item, project in self.project_choices[index]
                             if item.isSelected)
            if selected:
                projects_by_hub.append((hub_name, selected))
        return tuple(projects_by_hub)

    def update_tree_filters(self):
        if self.tree_revision is not None:
            self.file_tree.sendInfoToHTML("formats", json.dumps(sorted(self.checked_formats())))

    def load_file_tree(self):
        projects = self.checked_projects()
        if self.scanning_tree:
            return
        if not projects:
            self.ui.messageBox("Choose at least one project before loading the file tree.")
            return

        self.scanning_tree = True
        progress = None
        try:
            progress = self.ui.createProgressDialog()
            progress.show("Load file tree", "Reading project folders…", 0, sum(len(group) for _, group in projects))
            progress.isCancelButtonShown = True
            keys = set()

            def scan_folder(folder, name):
                progress.message = f"Reading folder: {name}"
                adsk.doEvents()
                if progress.wasCancelled:
                    return None
                children = []
                for file in items(folder.dataFiles):
                    category = file_category(file, file.fileExtension.lower().lstrip("."))
                    key = (file.id, category)
                    keys.add(key)
                    children.append({"name": file.name, "id": key[0], "category": category})
                for child in items(folder.dataFolders):
                    node = scan_folder(child, child.name)
                    if node is None:
                        return None
                    children.append(node)
                return {"name": name, "children": sorted(children, key=lambda node: (
                    "children" not in node, node["name"].casefold()
                ))}

            hubs = []
            for hub, selected_projects in projects:
                project_nodes = []
                for project in selected_projects:
                    node = scan_folder(project.rootFolder, project.name)
                    if node is None:
                        return
                    project_nodes.append(node)
                    progress.progressValue += 1
                hubs.append({"name": hub, "children": project_nodes})
            if projects != self.checked_projects():
                self.ui.messageBox("The project selection changed. Load the file tree again.")
                return

            revision = uuid4().hex
            selected = (self.tree_selection & keys) | (keys - self.tree_keys)
            payload = {
                "revision": revision, "nodes": hubs, "formats": sorted(self.checked_formats()),
                "unchecked": list(keys - selected), "labels": FORMATS,
            }
            if not self.file_tree.sendInfoToHTML("tree", json.dumps(payload)):
                raise RuntimeError("Fusion could not display the file tree.")
            self.tree_revision = revision
            self.tree_projects = projects
            self.tree_keys = keys
            self.tree_selection = selected
        finally:
            if progress is not None:
                progress.hide()
            self.scanning_tree = False

    def read_settings(self):
        destination = self.destination_path()
        formats = self.checked_formats()
        projects_by_hub = self.checked_projects()
        if destination is None or not formats or not projects_by_hub or self.scanning_tree:
            return None
        exclusions = frozenset(
            line.strip() for line in self.step_exclusions.text.splitlines() if line.strip()
        )
        return ExportSettings(
            destination, projects_by_hub, formats, self.skip_existing.value, exclusions,
            frozenset(self.tree_selection) if self.tree_revision is not None else None,
            suppress_open_warnings=self.suppress_open_warnings.value,
        )

    def confirm(self, args):
        self.settings = self.read_settings()
        error = ""
        if self.settings is None:
            error = "Choose a destination, at least one project, and a file type."
        elif self.tree_revision is not None:
            if self.tree_projects != self.settings.projects_by_hub:
                error = "The project selection changed. Load the file tree again."
            elif not any(category in self.settings.formats for _, category in self.tree_selection):
                error = "Select at least one file of a checked type in the file tree."
        if error:
            self.settings = None
            args.executeFailed = True
            args.executeFailedMessage = error

    def finished(self, args):
        # Defer both export and cancellation cleanup until the command is idle.
        if not self.dispatch_done.is_set():
            threading.Thread(target=self.queue_export, daemon=True).start()

    def queue_export(self):
        for _ in range(3):
            if self.dispatch_done.is_set():
                return
            if self.app.fireCustomEvent(self.export_event_id, "finish"):
                return
            # A callback may still arrive after a false return. Give it time
            # to claim the settings before trying to queue another event.
            if self.dispatch_done.wait(0.25):
                return

    def close(self):
        self.dispatch_done.set()
        for event, handler in reversed(self.handlers):
            try:
                event.remove(handler)
            except RuntimeError:
                # A command's events may already be invalid after its dialog closes.
                pass
        self.handlers.clear()
        try:
            if self.export_event:
                self.app.unregisterCustomEvent(self.export_event_id)
        finally:
            if self.definition and self.definition.isValid:
                self.definition.deleteMe()


def run(context):
    global _dialog
    app = adsk.core.Application.get()
    try:
        if app.isOffLine:
            app.userInterface.messageBox("Connect Fusion to the internet before exporting projects.")
            return
        hubs = []
        errors = []
        for hub in items(app.data.dataHubs):
            hub_name = hub.name
            try:
                projects = tuple(sorted(items(hub.dataProjects), key=lambda project: project.name.casefold()))
                if projects:
                    hubs.append((hub_name, projects))
            except Exception as error:
                errors.append(f"{hub_name}: {error}")
        if errors:
            app.userInterface.messageBox("Could not list projects for these hubs:\n\n" + "\n".join(errors))
        if not hubs:
            if not errors:
                app.userInterface.messageBox("No accessible Fusion projects were found.")
            return
        _dialog = ExportDialog(app, tuple(hubs))
        _dialog.show()
    except Exception:
        app.userInterface.messageBox("Could not open the export settings.\n\n" + traceback.format_exc())
        try:
            stop(context)
        finally:
            adsk.autoTerminate(True)


def stop(context):
    global _dialog
    dialog, _dialog = _dialog, None
    if dialog is not None:
        dialog.close()
