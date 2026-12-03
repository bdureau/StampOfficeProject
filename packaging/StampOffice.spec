# -*- mode: python ; coding: utf-8 -*-
"""
StampOffice - PyInstaller build of the five applications in ONE folder.

    pyinstaller --noconfirm --clean packaging/StampOffice.spec

Result (dist/StampOffice):

    StampAlbum.exe  AlbumConverter.exe  StampDatabase.exe  StampCatalogue.exe  StampPhoto.exe
    _internal/        Python, Qt and the libraries, shared by the five programs
    Images/ locale/ Help/        resources (found next to the executables)
    Databases/ Photos/           user data (empty folders if none in the sources)
    *.cfg                        default settings

"onedir" mode: nothing to unpack at each start (fast start), no UPX (UPX-packed
executables are often reported by antivirus programs). Each executable keeps its
own Python modules (PYZ archive): modules with the same name in two applications
(UndoCommands, ErrorHandler, ConfigFile...) do not conflict.
"""
import shutil
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent          # the 'office' folder
DIST_NAME = "StampOffice"

# (executable name, source folder, script, icon)
APPS = [
    ("StampAlbum", "StampAlbum", "StampAlbum.py", "stamp_book.ico"),
    ("AlbumConverter", "StampAlbum", "AlbumConverter.py", "conv_albumeasy.ico"),
    ("StampDatabase", "StampDatabase", "StampDatabase.py", "StampDB.ico"),
    ("StampCatalogue", "StampCatalogue", "StampCatalogue.py", "StampCatalogue.ico"),
    ("StampPhoto", "StampPhoto", "StampPhoto.py", "StampPhoto.ico"),
]

# Not used by the suite: kept out of the build (size)
EXCLUDES = ["tkinter", "matplotlib", "IPython", "notebook", "pytest", "PyQt5",
            "PySide2", "PySide6", "scipy", "sklearn", "torch"]

# Default settings copied next to the executables (source file -> name in the folder)
CONFIG_FILES = [
    ("StampAlbum/stamp_album.cfg", "stamp_album.cfg"),
    ("StampDatabase/StampDatabase.cfg", "StampDatabase.cfg"),
    ("StampCatalogue/StampCatalogue.cfg", "StampCatalogue.cfg"),
    ("StampPhoto/StampPhoto.cfg", "StampPhoto.cfg"),
]

collect_items = []
for name, folder, script, icon in APPS:
    a = Analysis(
        [str(ROOT / folder / script)],
        pathex=[str(ROOT / folder)],
        binaries=[],
        datas=[],
        hiddenimports=[],
        hookspath=[],
        runtime_hooks=[],
        excludes=EXCLUDES,
        noarchive=False,
    )
    pyz = PYZ(a.pure)
    icon_path = ROOT / folder / icon
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,          # binaries go to the shared _internal folder
        name=name,
        debug=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        icon=[str(icon_path)] if icon_path.exists() else None,
    )
    collect_items += [exe, a.binaries, a.datas]

coll = COLLECT(*collect_items, strip=False, upx=False, upx_exclude=[], name=DIST_NAME)

# ---------------------------------------------------------------------------
# Resources and default settings next to the executables
# ---------------------------------------------------------------------------
target = Path(DISTPATH) / DIST_NAME
for folder in ("Images", "locale"):
    shutil.copytree(ROOT / folder, target / folder, dirs_exist_ok=True)

# Manuals: the PDF files only (the .doc files are the sources of the manuals)
(target / "Help").mkdir(exist_ok=True)
for pdf in (ROOT / "Help").glob("*.pdf"):
    shutil.copy2(pdf, target / "Help" / pdf.name)

# User data: copied when present in the sources, otherwise empty folders
for folder in ("Databases", "Photos"):
    if (ROOT / folder).is_dir():
        shutil.copytree(ROOT / folder, target / folder, dirs_exist_ok=True)
    else:
        (target / folder).mkdir(exist_ok=True)

for source, name in CONFIG_FILES:
    if (ROOT / source).is_file():
        shutil.copy2(ROOT / source, target / name)
