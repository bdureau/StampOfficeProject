# StampCatalogue

[![Python 3.x](https://img.shields.io/badge/python-3.x-blue.svg)](https://www.python.org/)
[![PyQt6](https://img.shields.io/badge/GUI-PyQt6-green.svg)](https://riverbankcomputing.com/software/pyqt/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**StampCatalogue** is a modern desktop application designed for philatelists to manage stamp collections, and track missing stamps.

## 📦 Application Included

**StampCatalogue (`StampCatalogue.py`)**: An independent collection and inventory manager to track owned/missing stamps across multiple custom collections and export Excel mancolists.

---

### 📚 StampCatalogue (Collection & Mancolist Manager)
* **Central Collection Management:**
  * Centralized `collections.db` storing unlimited user-created collections (e.g., *"France Mint 1900-1950"*, *"Monaco Used"*), kept in the user folder (`%LOCALAPPDATA%\StampCatalogue`) with an automatic daily backup (last 10 kept) and *Back Up* / *Restore* commands in the Collection menu.
  * Each stamp of a collection is linked to its **catalogue record** (key): variants sharing a number are tracked separately, and correcting a number in StampDatabase keeps the link. Earlier files are converted automatically (a copy is kept).
  * Opens country databases (SQLite, or Microsoft Access when chosen in the settings) in **read-only mode** to guarantee catalogue integrity.
* **Filter & Search Module:**
  * Search stamps easily by Country, Type/Category, Year, or Yvert Catalog Number.
* **Detailed Stamp Record & Image Viewer:**
  * Complete stamp details (Face value, color, description).
  * Exact photo resolving engine, with the naming rule shared by the whole suite (`PhotoNames.py`).
* **Ownership Tracking:**
  * Track status (*Not Owned*, *Owned*, *Manco/Wanted*, *Ordered*), conditions (*MNH \*\**, *MH \**, *Cancelled*, *On Cover*), quantities, purchase prices, and custom notes.
* **Excel Mancolist Generation:**
  * **Statistics** (Tools > Statistics...): progress against the whole catalogue, owned / missing / wanted / ordered stamps, copies, total purchase price, split by condition and progress by stamp type.
  * Printable **PDF mancolist** (A4 landscape, headings repeated on every page, page numbers).
  * Export styled, auto-formatted `.xlsx` Excel spreadsheets of missing or wanted stamps for any active collection using `openpyxl` (a clear message is shown when the file is open in Excel).

---

## 🌐 Multi-Language Support

* Fully localized user interfaces in **English** and **French** powered by standard `gettext` catalogs; the language is switched without restarting.
* User manuals in PDF, in both languages (`Help/`).

---

## 🛠️ Installation & Setup

### Prerequisites

Ensure you have Python 3.9 or higher installed on your system (or use the Windows installer of the StampOffice suite).

### Dependencies

Install the required Python packages using `pip`:

```bash
pip install -r ../requirements.txt
```

> **Note on Databases:**  
> * **SQLite (Recommended):** Requires no additional system installation (uses Python standard library `sqlite3`).  
> * **Microsoft Access (`.mdb` / `.accdb`):** Requires `pyodbc` and Microsoft Access Database Engine Drivers installed on Windows.

---

## 🚀 Usage

### Running the Application

Launch the main application from the command line:

```bash
python StampCatalogue.py
```