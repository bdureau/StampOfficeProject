"""
StampOfficeCommon
-----------------
Modules shared by every application of the StampOffice suite (StampAlbum,
AlbumConverter, StampDatabase, StampCatalogue, StampPhoto). They were kept as
identical copies in each application folder; there is now a single copy here.

    ConfigFile    reading / writing of the .cfg files, settings shared by the suite
    ErrorHandler  message and error.log for unexpected errors
    SuiteIcons    icon set of the suite (Images/icons)
    PhotoNames    name and folder of the photo of a stamp
    Catalogue     reading of the country databases (SQLite / Access)
    CatalogueSync warning when the .db and .mdb versions of a country differ

Each program adds the folder of the suite (parent of this folder) to sys.path
before its own imports (lines at the top of each program); PyInstaller
finds the package through the pathex of the .spec files.

Author: Boris du Reau
Date: 2026-12-06
"""
