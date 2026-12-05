# Troubleshooting and report reference

## A project or design is missing

- Confirm the **Hub** scope and open the corresponding checklist under **Projects** to check the project.
- For 3D designs, enable both **Fusion designs (.f3d)** and **Linked assemblies (.step)**. The exporter walks the project root and nested folders. An internal component has its own export only if it is saved as a separate design document in a selected project.
- Save any open changes to the design, then rerun the export. The exporter operates on saved cloud files.
- Search `export-report.jsonl` for the project or file name. A folder-level error can explain why several files are missing.

## The Export button is disabled

Choose an existing destination directory and select at least one project and one file type. Use **Browse** if Fusion does not accept a typed path.

## Cancelling or restarting

**Cancel** stops between file operations. A cloud download or a Fusion file export already in progress can take time to finish. Completed files remain on disk. If **Scripts and Add-Ins** still spins after the current operation finishes, save open work and restart Fusion.

To apply an update to a linked script, replace the files in the linked folder and run the script again. If you move the folder, relink it in **Scripts and Add-Ins**.

## An existing export was reused

**Skip existing exports** uses prior reports in the same destination to match the Fusion file and output format. The reused file stays in its earlier run folder. To export a fresh copy, turn the checkbox off. The check does not compare source versions.

## Report status values

| Status | Meaning |
| --- | --- |
| `exported` | The file was written to the current run folder. |
| `exported_with_limitations` | A linked assembly was exported as STEP or a drawing as PDF. The detail explains what the output preserves. |
| `skipped` | The matching file type was disabled in the dialog. |
| `already_exists` | An earlier run already contains a matching export. The detail shows its location. |
| `failed` | Fusion or the local filesystem returned an error for the file, folder, or hub. |
| `finished`, `cancelled` | The final line summarizes the run. |

When reporting a problem, include your Fusion version, operating system, selected export options, and the relevant report entry or error message. Remove private project names, paths, and Fusion links before sharing.
