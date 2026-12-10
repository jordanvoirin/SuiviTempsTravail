# Construit dist\SuiviTemps.exe (un seul fichier, à partager avec les collègues).
# Utilise un environnement Python propre, hors du dossier synchronisé (%LOCALAPPDATA%\SuiviTemps-build),
# pour que l'exe ne contienne que le nécessaire.
#   .\construire-exe.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$venv = Join-Path $env:LOCALAPPDATA 'SuiviTemps-build\venv'
$py = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path $py)) {
    & "$env:LOCALAPPDATA\anaconda3\python.exe" -m venv $venv
    & $py -m pip install -q --disable-pip-version-check pyinstaller PyQt5 psutil pywin32 regex pillow
}
# Le Python d'Anaconda range des DLL (libffi pour ctypes…) dans Library\bin : PyInstaller doit les y trouver
$env:PATH = "$env:LOCALAPPDATA\anaconda3\Library\bin;$env:LOCALAPPDATA\anaconda3;$env:PATH"
New-Item -ItemType Directory -Force build | Out-Null
# Icône de l'exe : l'horloge bleue Triform de l'icône près de l'horloge
& $py -c @"
from PIL import Image, ImageDraw
im = Image.new('RGBA', (256, 256), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
d.ellipse((8, 8, 248, 248), fill='#0E4582')
d.line((128, 128, 128, 56), fill='white', width=26); d.line((128, 128, 184, 152), fill='white', width=26)
d.ellipse((115, 115, 141, 141), fill='white')
im.save('build/suivi.ico', sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
"@
# PyInstaller écrit sa progression sur stderr : on juge sur le code de retour
$ErrorActionPreference = 'Continue'
& $py -m PyInstaller --noconfirm --clean --onefile --windowed --name SuiviTemps `
    --icon "$PSScriptRoot\build\suivi.ico" `
    --add-data "$PSScriptRoot\suivi_temps\regles-defaut.csv;suivi_temps" `
    --hidden-import win32com.client `
    --exclude-module tkinter --exclude-module numpy `
    --distpath "$PSScriptRoot\dist" --workpath "$PSScriptRoot\build\work" --specpath "$PSScriptRoot\build" `
    "$PSScriptRoot\lanceur.py" 2>&1 | ForEach-Object { "$_" } | Select-String 'ERROR|WARNING: (Hidden|lib not found)|completed successfully'
if ($LASTEXITCODE -ne 0) { throw 'Échec de PyInstaller' }
Get-Item dist\SuiviTemps.exe | Select-Object Name, @{ n = 'Mo'; e = { [Math]::Round($_.Length / 1MB, 1) } }, LastWriteTime
