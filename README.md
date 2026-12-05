# Fusion Project Export

Run this Python script from Autodesk Fusion to export the latest saved files from the projects you select, including projects in shared hubs. Each run creates a new timestamped folder inside the destination you choose, with the hub, project, and subfolder structure preserved.

You need the Autodesk Fusion desktop app, access to the projects you want to export, an internet connection, and a writable destination. Fusion supplies the Python runtime.

## Install and run

1. Clone this repository or choose **Code → Download ZIP** on GitHub and extract it.
2. In Fusion, open **Utilities → Scripts and Add-Ins**.
3. Click **+ → Script or add-in from device** and select the `FusionProjectExport` folder containing the Python script, manifest, and `file_tree.html`.
4. Find **FusionProjectExport** in the list and click **Run**.
5. In **Fusion Project Export**, enter an existing destination folder or click **Browse**. Choose **All accessible hubs** or one hub. Under **Projects**, open each hub's checklist to choose individual projects. **Select all projects** and **Clear projects** apply to the current hub scope. All projects and file types are selected by default.
6. To select individual files, click **Load file tree**. Expand the hub, project, and folder branches. The **Include** checkboxes filter the tree by output type. Matching files start checked. Uncheck any you want to omit. Reload the tree after changing the project selection.
7. Click **Export**. The progress dialog shows the current project and file, and the bar advances as each project is processed. Use **Cancel** to stop between files. Completed exports stay on disk.

Enable **Skip existing exports** to reuse matching files recorded by previous runs in the same destination. The script matches the Fusion file link and output extension and checks that the earlier file exists and is nonempty. The setting is off by default. It does not compare source versions, so leave it off when you want a fresh export of updated designs. Existing files stay in their original run folders, and the new report lists their locations with the status `already_exists`.

In version 1.2.0, **Suppress open warnings** is available as an opt-in setting. It temporarily hides Fusion's in-command warnings while opening files. Failed opens are logged and the batch continues with the next file.

## Export formats

| Fusion project content | Local output |
| --- | --- |
| Part, assembly, and hybrid designs without external references | Native Fusion archives (`.f3d`) |
| Designs with external references | STEP (`.step`) containing assembly geometry |
| Drawings | One PDF per drawing containing all sheets |
| Downloadable uploads | Original file format |

The script includes saved design documents directly in each selected project and inside its nested folders. Enable both **Fusion designs (.f3d)** and **Linked assemblies (.step)** to include both kinds of design.

STEP does not preserve Fusion design history or cloud links. For a native linked assembly archive, open the design in Fusion and use **File → Export → Archive File**. For an editable drawing archive, use the Fusion web client. [Assembly archives](https://help.autodesk.com/view/fusion360/ENU/?caas=caas%2Fsfdcarticles%2Fsfdcarticles%2FHow-to-make-a-local-archive-back-up-file-in-Fusion-360.html) · [Drawing archives](https://help.autodesk.com/cloudhelp/ENU/Fusion-Drawing/files/DWG-EXPORT-F2D.htm)

Open `export-report.jsonl` in a text editor to find per-file results, failures, and links back to Fusion. Lines marked `exported_with_limitations` identify STEP and PDF exports, and `skipped` identifies files excluded by your format settings. File names may be shortened or adjusted for the local filesystem. The export covers saved files and folders visible through the desktop API. Project permissions, version history, and other cloud metadata are outside its scope. If a file type cannot be downloaded or exported through the API, the report records the failure and the run continues.

See [Troubleshooting and report reference](docs/TROUBLESHOOTING.md) for missing designs, cancellation, and repeat exports.

## Free to use

Fusion Project Export is free to use and provided as is, without warranty. Donations are entirely optional. If you’d like to support the project, you can [donate via PayPal.Me](https://paypal.me/bdiffenbaugh).
