"""Writes the WiX fragment that lists every file of the built app (PyInstaller's one-folder output).

    python scripts/make_wxs_files.py <app folder> <Files.wxs>

Each file gets its own component, with a GUID derived from its path so it stays the same from one build to
the next (Windows Installer upgrades depend on that). Each folder is removed again on uninstall.
"""
import hashlib
import sys
import uuid
from pathlib import Path
from xml.sax.saxutils import quoteattr

NAMESPACE = uuid.UUID("7d0b2a5e-3c1f-4b8e-9a6d-0f1e2d3c4b5a")


def ident(prefix: str, rel: str) -> str:
    """A valid, stable WiX identifier (at most 72 characters) for a relative path."""
    return f"{prefix}_{hashlib.sha1(rel.lower().encode()).hexdigest()[:30]}"


def main(app: Path, out: Path) -> None:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<Wix xmlns="http://schemas.microsoft.com/wix/2006/wi">', '  <Fragment>']
    components = []

    def walk(folder: Path, dir_id: str, depth: int):
        pad = "    " * depth
        items = sorted(folder.iterdir(), key=lambda p: (p.is_dir(), p.name.lower()))
        if not any(i.is_file() for i in items):
            # Only subfolders here: a component of its own removes this folder on uninstall.
            rel = folder.relative_to(app).as_posix() or "."
            comp_id = ident("cmp", rel + "/")
            lines.append(f"{pad}<Component Id={quoteattr(comp_id)} Guid=\"{{{uuid.uuid5(NAMESPACE, rel + '/')}}}\">")
            lines.append(f"{pad}  <RemoveFolder Id={quoteattr(ident('rmf', rel + '/'))} On=\"uninstall\" />")
            lines.append(f'{pad}  <RegistryValue Root="HKCU" Key="Software\\OmniPointer\\Folders" '
                         f'Name={quoteattr(rel)} Type="integer" Value="1" KeyPath="yes" />')
            lines.append(f"{pad}</Component>")
            components.append(comp_id)
        first = True
        for item in items:
            rel = item.relative_to(app).as_posix()
            if item.is_dir():
                sub_id = ident("dir", rel)
                lines.append(f"{pad}<Directory Id={quoteattr(sub_id)} Name={quoteattr(item.name)}>")
                walk(item, sub_id, depth + 1)
                lines.append(f"{pad}</Directory>")
                continue
            comp_id = ident("cmp", rel)
            file_id = "OmniPointerExe" if rel == "OmniPointer.exe" else ident("fil", rel)
            guid = uuid.uuid5(NAMESPACE, rel.lower())
            lines.append(f"{pad}<Component Id={quoteattr(comp_id)} Guid=\"{{{guid}}}\">")
            lines.append(f"{pad}  <File Id={quoteattr(file_id)} Source={quoteattr('$(var.AppDir)/' + rel)} "
                         f'KeyPath="yes" />')
            if first:   # one component per folder removes the folder when the app is uninstalled
                lines.append(f"{pad}  <RemoveFolder Id={quoteattr(ident('rmf', rel))} On=\"uninstall\" />")
                first = False
            lines.append(f"{pad}</Component>")
            components.append(comp_id)

    lines.append('    <DirectoryRef Id="INSTALLFOLDER">')
    walk(app, "INSTALLFOLDER", 3)
    lines.append("    </DirectoryRef>")
    lines.append('    <ComponentGroup Id="AppFiles">')
    lines += [f"      <ComponentRef Id={quoteattr(c)} />" for c in components]
    lines += ["    </ComponentGroup>", "  </Fragment>", "</Wix>"]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(components)} files listed in {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
