; Installateur d'Anyx (Inno Setup 6). Ne pas compiler directement :
; python installateur/construire.py, qui prépare build/dist/Anyx puis lance ce script.

#ifndef Version
  #define Version "1.0.0"
#endif
#ifndef Racine
  #define Racine ".."
#endif

[Setup]
; Ne jamais changer AppId : c'est lui qui permet de mettre Anyx à jour par-dessus.
AppId={{518AEEDF-5814-4D79-B5A4-0AEFA6BAAC42}
AppName=Anyx
AppVersion={#Version}
AppVerName=Anyx {#Version}
AppPublisher=Anyx
AppComments=Convertisseur de fichiers
VersionInfoVersion={#Version}
VersionInfoDescription=Installation d'Anyx
; Pour l'utilisateur seulement : pas de droits d'administrateur.
; {autopf} devient alors %LOCALAPPDATA%\Programs.
PrivilegesRequired=lowest
DefaultDirName={autopf}\Anyx
; Un seul écran : « Prêt à installer », avec le bouton « Installer ».
; À la fin, Anyx s'ouvre tout seul et l'installateur se ferme.
DisableWelcomePage=yes
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=no
DisableFinishedPage=yes
; Le fichier à donner, bien en vue à la racine du projet.
OutputDir={#Racine}
OutputBaseFilename=Installer Anyx
SetupIconFile={#Racine}\installateur\ressources\anyx.ico
UninstallDisplayIcon={app}\Anyx.exe
UninstallDisplayName=Anyx
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
; Le même nom que le verrou d'Anyx : l'installation demande de fermer Anyx s'il tourne.
AppMutex=Local\Anyx-une-seule-fenetre
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
ShowLanguageDialog=no

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Files]
Source: "{#Racine}\build\dist\Anyx\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Une mise à jour remplace tout le programme : sinon les fichiers d'une ancienne version
; restent (l'ancien FFmpeg pesait 422 Mo). Ce dossier ne contient que le programme,
; jamais les réglages ni les fichiers de l'utilisateur.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\Anyx"; Filename: "{app}\Anyx.exe"; Comment: "Convertisseur de fichiers"
; Sur le Bureau aussi : c'est là qu'on le cherche d'abord.
Name: "{autodesktop}\Anyx"; Filename: "{app}\Anyx.exe"; Comment: "Convertisseur de fichiers"
; Clic droit sur des fichiers > Envoyer vers > Anyx : ils arrivent directement dans la liste.
Name: "{usersendto}\Anyx"; Filename: "{app}\Anyx.exe"; Comment: "Convertir avec Anyx"

[Run]
; Anyx s'ouvre dès la fin de l'installation. LibreOffice reste proposé dans Anyx lui-même.
Filename: "{app}\Anyx.exe"; Flags: nowait skipifsilent

[UninstallDelete]
; Les réglages et le journal, puis le profil de LibreOffice propre à Anyx.
; Jamais les fichiers convertis : ils sont dans le dossier choisi par l'utilisateur.
Type: filesandordirs; Name: "{userappdata}\Anyx"
Type: filesandordirs; Name: "{localappdata}\Anyx"
