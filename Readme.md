# StampOfficeProject

**A suite of desktop applications for stamp collectors and philatelists.**

StampOfficeProject is a Python-based application suite for creating personalized stamp album pages, managing stamp collections, and maintaining stamp catalogue databases. It provides graphical tools to organize stamps, design printable album pages, track collection status, administer catalogue records, process stamp images, and convert albums from third-party formats.

Originally developed in VBA for Excel in the early 2000s, the project has evolved into a set of Python desktop applications built with PyQt6.

## Applications

The suite consists of five complementary applications:

### 1. StampAlbum — Stamp Album Creator

Create and customize stamp album pages using stamp catalogue data and images.

**Features**

- Design album pages in A4 or US Letter format, in portrait or landscape orientation.
- Browse country-specific stamp catalogues and select stamps by catalogue information.
- Arrange, align, and distribute stamps on a page.
- Use grids, zoom controls, rulers, and guide lines for precise positioning.
- Add text, rich-text content, images, decorative borders, page numbers, and headers.
- Organize pages using a tabbed interface and page thumbnails.
- Undo and redo editing operations (including text changes and pastes).
- Copy, cut and paste every kind of object, on the same page or another one; successive pastes are offset.
- Import album layouts from AlbumEasy text files.
- Save (Ctrl+S) and Save As (Ctrl+Shift+S); the previous version is kept as `<album>.sta.bak`.
- Automatic recovery copy every few minutes, offered back after an abnormal shutdown.
- Recent albums list; albums open with a double-click once the installer has associated `.sta` files.
- Preview and export individual pages or complete albums to PDF.
- Interface language (English / French) switched without restarting.

StampAlbum is designed to provide a flexible, graphical alternative to manually preparing album pages.

### 2. StampCatalogue — Collection Manager

Manage personal stamp collections using the catalogue databases.

**Features**

- Create and manage multiple collections.
- Search catalogue records by country, stamp type, year, and Yvert catalogue number.
- View stamp descriptions, face values, and available photographs.
- Track ownership status, including owned, missing, wanted, and ordered stamps.
- Record stamp condition, quantity, purchase price, and personal notes.
- Generate mancolists of missing or wanted stamps as Excel files (`.xlsx`) or printable PDF files.
- Show the statistics of a collection: progress against the catalogue, figures, progress by stamp type.
- Access country catalogues (SQLite or Microsoft Access) without modifying their records.
- Each stamp of a collection is linked to its catalogue record: variants sharing a number are tracked separately.
- The collections are kept in the user folder, with an automatic daily backup and Back up / Restore commands.

StampCatalogue separates the reference catalogue from personal collection data, allowing the same catalogue to support different collections.

### 3. StampDatabase — Catalogue Administration

Maintain the country-specific stamp databases used by the other applications.

**Features**

- Browse and edit stamp catalogue records.
- Add, modify, and delete stamp records.
- Edit records in the form or directly in the table.
- Import and export catalogue data using CSV (UTF-8 or Excel/Windows encoding) and Excel files; records already present are updated instead of duplicated.
- Manage the stamp mount boxes (pochettes) used by StampAlbum.
- Undo and redo database editing operations (a whole import is undone at once).
- Interface language switched without restarting.
- Inspect catalogue metadata, including author, country, description, version, catalogue, and language.
- Support SQLite and Microsoft Access databases.
- Check the availability of Microsoft Access database support.
- Convert or migrate catalogue data between supported database formats where applicable.

StampDatabase is intended for catalogue maintenance rather than everyday collection tracking.

### 4. StampPhoto — Stamp Photo & Scan Processor

Browse, inspect, and batch-convert stamp photographs and scans into standardized resolutions without altering original files.

**Features**

- Browse image collections (supporting JPG, PNG, BMP, TIFF, and WEBP formats) with natural sorting.
- Search images by filename with prefix matching and wildcard support (`*`, `?`).
- Inspect image metadata, including dimensions, file size, format, DPI resolution, and calculated physical stamp dimensions in millimeters.
- Batch convert images to JPG in low (800 px), medium (1,600 px), or high (2,400 px) resolutions, or generate all three sizes at once.
- Safe file handling: detects existing destination files with options to replace, keep, or cancel; handles EXIF rotation and converts transparent backgrounds to white.
- Non-blocking batch processing with progress tracking, pause/stop capability, and detailed failure reports.
- Multi-language interface (English and French) switchable on the fly.

### 5. AlbumConverter — Batch Album Converter

Convert stamp album files created with external programs into native StampAlbum projects (`.sta`) in batch mode.

**Features**

- Batch convert single or multiple album projects without launching the main StampAlbum editor.
- Support for **AlbumEasy** description files (`.txt`), retaining page setups, margins, borders, titles, text layouts, stamp alignments, and associated images.
- Support for **Feuille Album 4** Excel workbooks (`.xls`, Excel 97–2003), mapping each page sheet, shape group, text description, and embedded picture to StampAlbum structures.
- Flexible conflict resolution for existing destination files (ask, replace, skip, or auto-rename).
- Generates detailed execution reports summarizing converted pages, stamps, warnings, or errors.
- Fully compatible with the StampAlbum ecosystem, sharing its core data structures, models, and importers.

## Architecture

The applications share a common set of resources and work together as a desktop suite.

```text
StampOfficeProject/
├── Databases/       # Master and country catalogue databases (catalogue_sync.json: .db / .mdb agreement)
├── Help/            # User manuals and help resources
├── Images/          # Application icons and graphical resources
├── Photos/          # Stamp photographs
├── locale/          # Localization resources
├── StampAlbum/      # Album-page editor and AlbumConverter utility
├── StampCatalogue/  # Collection and mancolist manager
├── StampDatabase/   # Catalogue administration
├── StampPhoto/      # Stamp photo viewer and converter
├── StampOfficeCommon/ # Modules shared by every program (settings, catalogues, photos, icons, errors)
├── packaging/       # Build of the executables and of the Windows installer
├── StampOffice.cfg  # Settings shared by the suite (language, database type)
└── requirements.txt # Python dependencies
```

Shared code is kept identical in the application folders that need it:
`ErrorHandler.py` (unexpected errors), `ConfigFile.py` (settings format),
`PhotoNames.py` (picture file names of the stamps) and `SuiteIcons.py` (icons).

### One look for the whole suite

- The five programs share one icon set (`Images/icons`, built by `packaging/icons/make_icons.py`):
  same 24 px grid and stroke, ink for the object, blue for the action, red only for delete, stop and quit;
  an action on an object is the object plus a badge (+ create, x delete, pencil edit, gear, i...).
- The menus follow the same order everywhere: File, Edit, the program's own menus, Configuration
  (Settings..., Language), Help (User Manual F1, About). Quit (Ctrl+Q) is the last item of the File menu.
- One toolbar per menu, as in Stamp Album, with 24 px icons; the same shortcuts in every program.

### Technology stack

| Component | Technology |
|---|---|
| Programming language | Python 3 |
| Desktop interface | PyQt6 |
| Reference databases | SQLite / Microsoft Access |
| Database access | `sqlite3`, optional `pyodbc` |
| Image processing | `Pillow` (PIL) |
| Excel binary parsing | `olefile` (for Feuille Album 4 `.xls` files) |
| Excel import / export | `openpyxl` |
| Spell checking | `pyspellchecker` (StampAlbum rich texts) |
| Catalogue translation | `pandas`, `deep-translator` (StampDatabase, internet) |
| Executables and installer | PyInstaller, Inno Setup 6 |
| Album output | PDF through Qt printing facilities |
| Localization | GNU gettext and Qt translations |

## Requirements

- Python 3.9 or later (64-bit).
- The packages listed in `requirements.txt`: PyQt6, Pillow, openpyxl, pyspellchecker, olefile, pandas, deep-translator.
- Optional: `pyodbc` and a compatible Microsoft Access ODBC driver for Microsoft Access database support.

SQLite support is provided by Python's standard library and does not require a separate database server.

## Installation

### Windows installer (recommended for users)

Run `StampOffice-Setup-<version>.exe`:

- installation for the current user (no administrator rights) or for all users (`C:\Program Files`);
- Start menu shortcuts for the five programs, optional desktop icon, optional association of `.sta` albums with StampAlbum;
- updates replace the programs but never the catalogues (`Databases`), the photos (`Photos`) or the settings; uninstalling keeps them too.

The installer is built from the sources with `packaging\build.bat` (PyInstaller + Inno Setup); see `packaging/Construire.md`.
The five executables share one folder and one copy of Python and Qt (`_internal`).

### From the sources

### 1. Clone the repository

```bash
git clone https://github.com/bdureau/StampOfficeProject.git
cd StampOfficeProject
```

### 2. Install the Python dependencies

```bash
python -m pip install -r requirements.txt
```

`requirements.txt` also installs `pyodbc` on Windows, for Microsoft Access database support.

On Windows, a compatible Microsoft Access Database Engine ODBC driver must also be installed. Its availability depends on the operating system and driver architecture.

### 3. Prepare the application resources

Ensure that the required catalogue databases and resource directories are present.

The applications expect the shared resources to be organized alongside the application directories, including:

- `Databases/`
- `Images/`
- `Photos/`, where stamp photographs are stored
- `Help/`
- `locale/`

The master database and country-specific catalogues must be available in the configured database format.

**Note:** The repository may not include all catalogue databases or stamp photographs required for a complete working installation. Use the appropriate data files for your collection and configuration.

## Running the applications

Run the following commands from the repository root:

### StampAlbum

```bash
python StampAlbum/StampAlbum.py
```

### StampCatalogue

```bash
python StampCatalogue/StampCatalogue.py
```

### StampDatabase

```bash
python StampDatabase/StampDatabase.py
```

### StampPhoto

```bash
python StampPhoto/StampPhoto.py
```

### AlbumConverter

```bash
python StampAlbum/AlbumConverter.py
```

Each application starts its own graphical interface.

## Database organization

The suite uses a master database and country-specific catalogue databases.

### Master database

The master database (`Databases/master.db`) provides shared reference information, in particular the stamp mount boxes
(table `StampBox`: name, width, height in mm). The mount boxes are managed in StampDatabase, menu
*Tools > Mount Boxes (Pochettes)…*; `master.db` is created there if it does not exist.

### Country databases

Country databases contain stamp catalogue records, including fields such as:

- Catalogue number and year.
- Stamp type or category.
- Face value and colour.
- Description.
- Stamp dimensions.
- Sequence and related catalogue identifiers.

The exact schema depends on the database format and the catalogue data available.

### Personal collections

StampCatalogue maintains collection-specific information separately from the reference catalogues. This includes ownership status, condition, quantities, purchase prices, and notes.

This separation allows catalogue records to be reused across multiple personal collections.
The collections (`collections.db`) are stored in the user folder (`%LOCALAPPDATA%\StampCatalogue` on Windows),
with an automatic daily backup (last 10 kept in `backups`). A file left in `Databases/` by an earlier version is
moved there automatically, and converted to the current format (stamps linked to their record key).

### Settings and user files

All the applications use the same settings format (`[General]` section, keys such as `language` = fr|en and
`db_type` = sqlite|access). Each settings file is kept next to the programs, or in the user folder when the
program folder is write-protected. The user folder of each application (`%LOCALAPPDATA%\<application>`)
also holds the error log (`error.log`) and, for StampAlbum, the automatic recovery copies (`autosave`).

### Stamp photos

The photo of a stamp is found in `Photos/<country>/` by its file name, built from the catalogue number with the
same rule in every application (`PhotoNames.py`), for example `T01-000-12.jpg` or `T01-030-12-a.jpg`
(airmail stamp 12, sub-number a).

## Typical workflows

### Creating an album

1. Launch StampAlbum (or use AlbumConverter to import existing AlbumEasy or Feuille Album 4 collections).
2. Create or open an album page.
3. Select stamps from the available catalogue.
4. Arrange and align stamps on the page.
5. Add titles, captions, images, and decorative elements.
6. Save the album (Ctrl+S) and export the pages to PDF.

### Preparing pictures

1. Launch StampPhoto.
2. Select the source folder containing stamp scans or photographs.
3. Choose the target resolution (low, medium, high, or all).
4. Run batch conversion to produce optimized JPEG images for albums or mancolists.

### Managing a collection

1. Launch StampCatalogue.
2. Select a country catalogue.
3. Create or select a personal collection.
4. Search for stamps and update their ownership information.
5. Export a mancolist to Excel when needed.

### Maintaining a catalogue

1. Launch StampDatabase.
2. Open the appropriate country database.
3. Review or edit catalogue records.
4. Import or export CSV or Excel data as required (existing records are updated, not duplicated).
5. Save the changes and verify the catalogue in the other applications.

Always back up catalogue databases before performing bulk imports or significant record changes.

## Language support

The applications include localization support for English and French.

Translations are managed through gettext catalogs and application-specific language modules. The language
can be changed in each application's settings and is applied immediately. The user manuals (PDF, in `Help/`)
exist in both languages; their chapter "What's new in version 2026.12" describes the latest changes.

## Related project

**Access to SQLite converter:**  
https://github.com/bdureau/accessToSqlite

This companion project is relevant when migrating catalogue databases from Microsoft Access to SQLite.

## Author

**Boris du Reau**

GitHub: https://github.com/bdureau

## License

Please consult the repository's license file for the applicable licensing terms. If the project is intended to be distributed under the MIT License, include the corresponding `LICENSE` file in the repository root.