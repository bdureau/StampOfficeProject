# Construire StampOffice (programmes + installateur)

## Ce qu'il faut sur le PC Windows (une seule fois)
1. **Python 3.9 ou plus récent, 64 bits** — https://www.python.org (cocher « Add Python to PATH »).
2. **Inno Setup 6.3 ou plus récent** — https://jrsoftware.org/isinfo.php (installation standard ;
   la traduction française de l'assistant est incluse).

## Construire
Double-cliquer sur `packaging\build.bat`. Le script :
1. crée un environnement Python isolé `.venv` (la première fois) et installe `requirements.txt` + PyInstaller ;
2. construit les cinq programmes dans **`dist\StampOffice\`** (dossier commun, Qt une seule fois dans `_internal`) ;
3. construit l'installateur **`installer\StampOffice-Setup-2026.12.exe`**.

`dist\StampOffice` est aussi utilisable tel quel (version portable, à copier sur une clé USB par exemple).

## Contenu du dossier installé
```
StampOffice\
  StampAlbum.exe  AlbumConverter.exe  StampDatabase.exe  StampCatalogue.exe  StampPhoto.exe
  _internal\                  Python, Qt et bibliothèques (partagés)
  Images\  locale\  Help\     ressources (remplacées à chaque mise à jour)
  Databases\  Photos\         vos catalogues, collection, pochettes, photos
  *.cfg                       réglages par défaut
```

## L'installateur
- Installe **pour l'utilisateur courant** (sans droits administrateur, dans `%LOCALAPPDATA%\Programs\StampOffice`),
  ou **pour tous les utilisateurs** au choix (`C:\Program Files\StampOffice` ; les dossiers `Databases` et
  `Photos` sont alors rendus modifiables par les utilisateurs).
- Raccourcis dans le menu Démarrer pour les cinq programmes, icône Stamp Album sur le bureau (option).
- Option « Ouvrir les albums (.sta) avec Stamp Album » : double-clic sur un album pour l'ouvrir.
- **Mise à jour** : relancer un installateur plus récent. Les programmes et ressources sont remplacés ;
  `Databases`, `Photos` et les fichiers `.cfg` ne sont **jamais** remplacés.
- **Désinstallation** : supprime les programmes, mais **conserve** `Databases`, `Photos` et les réglages.
- Les copies de secours, journaux d'erreurs et réglages (si le dossier du programme est protégé) sont dans
  `%LOCALAPPDATA%\StampAlbum`, `%LOCALAPPDATA%\StampDatabase`, etc.

## Nouvelle version
Changer le numéro dans `packaging\StampOffice.iss` (`#define AppVersion`) avant de construire.
Ne jamais changer `AppId` : c'est lui qui permet la mise à jour d'une installation existante.

## Catalogues fournis avec l'installateur (facultatif)
Placer un dossier `Databases` (et/ou `Photos`) à côté des dossiers `StampAlbum`, `Help`… avant de construire :
son contenu est installé chez l'utilisateur uniquement s'il n'a pas déjà ces fichiers.

## Icônes
Les icônes des menus et des barres d'outils des cinq programmes forment un seul jeu, rangé dans
`Images\icons` : une source SVG et des PNG de 16, 24, 32 et 48 px par icône. Les dessins sont décrits dans
`packaging\icons\iconset.py` (grille de 24 px, traits de 2 px, encre `#2F3B4C`, accent `#1F7AE0`,
rouge `#D64541` réservé à supprimer, arrêter et quitter). Après une modification :

    python packaging\icons\make_icons.py

Les programmes chargent ces fichiers avec `SuiteIcons.py`, copié à l'identique dans chaque dossier de programme.
