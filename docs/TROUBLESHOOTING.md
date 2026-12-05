# Troubleshooting and report reference

## A project or design is missing

- Confirm the **Hub** scope and open the corresponding checklist under **Projects** to check the project.
- For 3D designs, enable both **Fusion designs (.f3d)** and **Linked assemblies (.step)**. The exporter walks the project root and nested folders. An internal component has its own export only if it is saved as a separate design document in a selected project.
- Save any open changes to the design, then rerun the export. The exporter operates on saved cloud files.
- Search `export-report.jsonl` for the project or file name. A folder-level error can explain why several files are missing.

## The Export button is disabled

Choose an existing destination directory and select at least one project and one file type. Use **Browse** if Fusion does not accept a typed path.

## A file is missing from the selection tree

The tree shows files that match the checked **Include** types. Expand the hub, project, and folder branches to find them. If you changed the selected projects, click **Load file tree** again. Files you uncheck are marked `skipped` in the report. If the tree is blank after updating the script, check that `file_tree.html` is beside the Python script and manifest.

## A warning appears while opening a file

In version 1.2.0 or later, try **Suppress open warnings** in the export dialog. The option is off by default and temporarily changes Fusion's **Show in-command errors and warnings** preference during each document open. The original preference is restored when the open call returns, including on failure. File and folder errors are logged in the report while the batch continues.

Fusion can still show other modal prompts, and a blocked open or STEP translation must return before the script can continue. Check the progress dialog or the last `processing` entry in the report for the current stage.

## A large export appears to hang

The progress dialog shows whether Fusion is listing a folder, opening a document, translating an export, or downloading an upload. The bar advances by project. If the interface stops repainting, open the current run's `export-report.jsonl` in a text editor. Each `processing` entry is written before the operation starts, so the last entry can identify the current file and stage even if Fusion is busy.

Fusion's desktop design-open and export calls are synchronous. Large assemblies can take time to load referenced designs and translate geometry to STEP. Cancel takes effect after the current Fusion call returns. If a run is interrupted, keep its report and enable **Skip existing exports** when rerunning to reuse files already written.

To defer an individual assembly, keep **Linked assemblies (.step)** checked and paste the assembly's full `source` value from the report into **Exclude STEP paths**. Enter one path per line, starting with the hub name. Use the exact spelling and capitalization from the report. Exclusions apply to the current run. Matching assemblies are marked `skipped` in the report. Other assemblies continue to export.

## Cancelling or restarting

**Cancel** stops between file operations. A cloud download or a Fusion file export already in progress can take time to finish. Completed files remain on disk. If **Scripts and Add-Ins** still spins after the current operation finishes, save open work and restart Fusion.

To apply an update to a linked script, replace the files in the linked folder and run the script again. If you move the folder, relink it in **Scripts and Add-Ins**.

## An existing export was reused

**Skip existing exports** uses prior reports in the same destination to match the Fusion file and output format. The reused file stays in its earlier run folder. To export a fresh copy, turn the checkbox off. The check does not compare source versions.

## Report status values

| Status | Meaning |
| --- | --- |
| `processing` | A folder or file operation is about to start. |
| `exported` | The file was written to the current run folder. |
| `exported_with_limitations` | A linked assembly was exported as STEP or a drawing as PDF. The detail explains what the output preserves. |
| `skipped` | The file type was disabled, the file was unchecked in the tree, or the assembly was on the STEP exclusion list. |
| `already_exists` | An earlier run already contains a matching export. The detail shows its location. |
| `failed` | Fusion or the local filesystem returned an error for the file, folder, or hub. |
| `finished`, `cancelled` | The final line summarizes the run. |

When reporting a problem, include your Fusion version, operating system, selected export options, and the relevant report entry or error message. Remove private project names, paths, and Fusion links before sharing.
