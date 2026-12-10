# Installer.ps1 — démarrage automatique du suivi à l'ouverture de session (sans droits admin)
# et raccourcis "Rapport du jour" / "Rapport de la semaine" dans le menu Démarrer.
#   .\Installer.ps1                 installe et démarre le suivi
#   .\Installer.ps1 -Desinstaller   retire les raccourcis et arrête le suivi (les données restent)

param([switch]$Desinstaller)

$racine = $PSScriptRoot
$demarrage = [Environment]::GetFolderPath('Startup')
$menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Suivi du temps'
$lnkDemarrage = Join-Path $demarrage 'Suivi du temps.lnk'
$vbs = Join-Path $racine 'lancer-suivi.vbs'

function Stop-Suivi {
    Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
        Where-Object { $_.CommandLine -like '*Suivi-Activite.ps1*' -or $_.CommandLine -like '*Suivi-Direct.ps1*' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
}

if ($Desinstaller) {
    Stop-Suivi
    Remove-Item $lnkDemarrage, $menu -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host 'Suivi arrêté et raccourcis retirés. Les relevés restent dans donnees\.'
    return
}

# Lanceur invisible (pas de fenêtre PowerShell à l'écran)
# lancer-suivi.vbs : enregistreur + icône temps réel (ouverture de session)
# lancer-direct.vbs : icône seule (pour la relancer si on l'a fermée)
$vbsDirect = Join-Path $racine 'lancer-direct.vbs'
function Get-LigneVbs($script, $arguments = '') {
    $cmd = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""' + (Join-Path $racine $script) + '""' + $(if ($arguments) { " $arguments" })
    "CreateObject(""WScript.Shell"").Run ""$cmd"", 0, False"
}
Set-Content $vbs -Encoding ASCII -Value @((Get-LigneVbs 'Suivi-Activite.ps1'), (Get-LigneVbs 'Suivi-Direct.ps1'))
Set-Content $vbsDirect -Encoding ASCII -Value (Get-LigneVbs 'Suivi-Direct.ps1' '-AfficherAuDemarrage')

$sh = New-Object -ComObject WScript.Shell
function New-Raccourci($chemin, $cible, $arguments, $description) {
    $l = $sh.CreateShortcut($chemin)
    $l.TargetPath = $cible
    $l.Arguments = $arguments
    $l.WorkingDirectory = $racine
    $l.Description = $description
    $l.Save()
}

New-Raccourci $lnkDemarrage "$env:WINDIR\System32\wscript.exe" "`"$vbs`"" 'Enregistre la fenêtre active pour le suivi du temps'

New-Item -ItemType Directory -Force $menu | Out-Null
$rapport = Join-Path $racine 'Rapport-Activite.ps1'
$ps = "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe"
foreach ($r in @(
        @('Rapport du jour', 'Aujourdhui'),
        @('Rapport d''hier', 'Hier'),
        @('Rapport de la semaine', 'Semaine'),
        @('Rapport de la semaine précédente', 'SemainePrecedente'),
        @('Rapport du mois', 'Mois'))) {
    New-Raccourci (Join-Path $menu "$($r[0]).lnk") $ps "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$rapport`" -Periode $($r[1])" $r[0]
}
# Ouvert dans le Bloc-notes : Excel réenregistrerait le fichier dans un autre encodage
New-Raccourci (Join-Path $menu 'Règles de classement.lnk') "$env:WINDIR\System32\notepad.exe" "`"$(Join-Path $racine 'regles.csv')`"" 'Associer fenêtres et tâches'
New-Raccourci (Join-Path $menu 'Suivi en temps réel.lnk') "$env:WINDIR\System32\wscript.exe" "`"$vbsDirect`"" 'Icône près de l''horloge : temps du jour et discussions'
New-Raccourci (Join-Path $menu 'Dossier du suivi.lnk') $racine '' 'Relevés et rapports'

# Démarre tout de suite (le verrou interne empêche un doublon)
Start-Process "$env:WINDIR\System32\wscript.exe" "`"$vbs`""
Write-Host "Installé. Le suivi tourne et redémarrera à chaque ouverture de session."
Write-Host "Rapports : menu Démarrer > Suivi du temps."
