# Commun.ps1 — fonctions partagées par le rapport et l'icône temps réel.
# À charger par dot-sourcing :  . (Join-Path $PSScriptRoot 'Commun.ps1')

$racineSuivi = $PSScriptRoot
$dossierDonnees = Join-Path $racineSuivi 'donnees'
$fichierRegles = Join-Path $racineSuivi 'regles.csv'
$fichierManuel = Join-Path $dossierDonnees 'manuel.csv'      # discussions, réunions… saisies à la main
$fichierEnCours = Join-Path $dossierDonnees 'en-cours.json'  # discussion démarrée, pas encore terminée
$utf8Bom = New-Object System.Text.UTF8Encoding($true)

# En réunion ou devant une vidéo on ne touche pas le clavier : pas de coupure pour inactivité
$processusPassifs = @('ms-teams', 'Teams', 'Zoom', 'vlc', 'Video.UI')

# Catégories d'outils qui ne sont pas des projets : pas proposées dans la liste des discussions
$tachesOutils = @('Non classé', 'Mails', 'Navigateur web', 'Claude', 'PDF', 'Explorateur de fichiers', 'Réunions / Teams')

# Pauses et toilettes : comptées dans le temps de travail, mais sur une ligne à part
$naturesPause = @('Pause', 'Toilettes')
$categoriePause = 'Pauses'
# Absences personnelles : elles effacent le relevé de la période (on n'était pas devant
# l'écran) sans compter de temps.
$naturesHorsTravail = @('Personnel')

# Ce qui n'est pas un projet (outils, non classé) est regroupé sous ce libellé
$sansProjet = 'Sans projet identifié'
# Ordre d'affichage : projets (0), pauses (1), sans projet (2)
function Get-RangCategorie([string]$p) { if ($p -eq $sansProjet) { 2 } elseif ($p -eq $categoriePause) { 1 } else { 0 } }

function Get-Projet([string]$tache) {
    if (-not $tache -or $tachesOutils -contains $tache -or $tache -like '*(non classé)*') { return $sansProjet }
    return $tache
}

# ---------- Règles ----------
$script:regles = @()
$script:reglesDate = [datetime]::MinValue
$script:cacheTaches = @{}

function Update-ReglesSuivi {
    # Relit regles.csv seulement s'il a changé (l'icône temps réel tourne toute la journée)
    $date = (Get-Item $fichierRegles).LastWriteTime
    if ($date -eq $script:reglesDate) { return }
    $lignes = [IO.File]::ReadAllLines($fichierRegles, [Text.Encoding]::UTF8) |
        Where-Object { $_.Trim() -ne '' -and -not $_.TrimStart().StartsWith('#') }
    $script:regles = @(foreach ($r in ($lignes | ConvertFrom-Csv -Delimiter ';')) {
        try {
            [pscustomobject]@{
                Tache = $r.Tache
                Regex = New-Object System.Text.RegularExpressions.Regex($r.Motif, 'IgnoreCase')
                Champ = if ($r.Champ) { $r.Champ } else { 'Tout' }
                # Période de validité facultative (AAAA-MM-JJ, bornes incluses)
                Du    = if ($r.Du) { [datetime]::ParseExact($r.Du.Trim(), 'yyyy-MM-dd', $null) } else { [datetime]::MinValue }
                Au    = if ($r.Au) { [datetime]::ParseExact($r.Au.Trim(), 'yyyy-MM-dd', $null) } else { [datetime]::MaxValue }
            }
        } catch { Write-Warning "Règle ignorée (motif ou date invalide) : $($r.Tache) ; $($r.Motif)" }
    })
    $script:cacheTaches = @{}
    $script:reglesDate = $date
}

function Get-Tache([string]$processus, [string]$titre, [datetime]$jour) {
    $cle = "$($jour.ToString('yyyyMMdd'))`t$processus`t$titre"
    if ($script:cacheTaches.ContainsKey($cle)) { return $script:cacheTaches[$cle] }
    $resultat = $null
    foreach ($r in $script:regles) {
        if ($jour -lt $r.Du -or $jour -gt $r.Au) { continue }
        $texte = switch ($r.Champ) { 'Titre' { $titre } 'Processus' { $processus } default { "$processus $titre" } }
        $m = $r.Regex.Match($texte)
        if ($m.Success) {
            $resultat = $r.Tache
            for ($g = $m.Groups.Count - 1; $g -ge 1; $g--) { $resultat = $resultat.Replace("`$$g", $m.Groups[$g].Value) }
            break
        }
    }
    if (-not $resultat) { $resultat = 'Non classé' }
    $script:cacheTaches[$cle] = $resultat
    return $resultat
}

# ---------- Noms d'applications ----------
# Nom lisible à partir du nom de processus ; un processus absent de la liste garde son nom brut.
$nomsApplications = @{
    'olk' = 'Outlook'; 'OUTLOOK' = 'Outlook'; 'ms-teams' = 'Teams'; 'Teams' = 'Teams'
    'EXCEL' = 'Excel'; 'WINWORD' = 'Word'; 'POWERPNT' = 'PowerPoint'; 'ONENOTE' = 'OneNote'
    'qgis-bin' = 'QGIS'; 'qgis' = 'QGIS'; 'CadnaA' = 'CadnaA'; 'EASE' = 'EASE'; 'EaseWall' = 'EASE Wall'
    'claude' = 'Claude'; 'vivaldi' = 'Vivaldi'; 'chrome' = 'Chrome'; 'msedge' = 'Edge'; 'firefox' = 'Firefox'
    'explorer' = 'Explorateur Windows'; 'PDFgear' = 'PDFgear'; 'Acrobat' = 'Acrobat'; 'AcroRd32' = 'Acrobat Reader'
    'FileMaker Pro' = 'FileMaker Pro'; 'FreeFileSync_x64' = 'FreeFileSync'; 'WhatsApp.Root' = 'WhatsApp'
    'WindowsTerminal' = 'Terminal'; 'Code' = 'VS Code'; 'notepad' = 'Bloc-notes'
    'SnippingTool' = 'Outil Capture'; 'Photos' = 'Photos'; 'SecuExtender' = 'VPN Zyxel'
    'SearchHost' = 'Windows (recherche, menu)'; 'StartMenuExperienceHost' = 'Windows (recherche, menu)'
    'ShellExperienceHost' = 'Windows (recherche, menu)'; 'ShellHost' = 'Windows (recherche, menu)'
}
function Get-NomApplication([string]$processus) {
    if (-not $processus) { return 'Bureau Windows' }
    if ($nomsApplications.ContainsKey($processus)) { return $nomsApplications[$processus] }
    return $processus
}

# ---------- Saisies manuelles (discussions, réunions, téléphone) ----------
function Read-EnCours {
    if (-not (Test-Path $fichierEnCours)) { return $null }
    try {
        $j = [IO.File]::ReadAllText($fichierEnCours, [Text.Encoding]::UTF8) | ConvertFrom-Json
        return [pscustomobject]@{
            Debut  = [datetime]::ParseExact($j.Debut, 'yyyy-MM-ddTHH:mm:ss', $null)
            Tache  = $j.Tache; Nature = $j.Nature; Note = $j.Note
        }
    } catch { return $null }
}

function Save-EnCours($debut, [string]$tache, [string]$nature, [string]$note) {
    $o = [ordered]@{ Debut = $debut.ToString('yyyy-MM-ddTHH:mm:ss'); Tache = $tache; Nature = $nature; Note = $note }
    [IO.File]::WriteAllText($fichierEnCours, ($o | ConvertTo-Json), $utf8Bom)
}

function Clear-EnCours { Remove-Item -LiteralPath $fichierEnCours -ErrorAction SilentlyContinue }

function Add-SaisieManuelle([datetime]$debut, [datetime]$fin, [string]$tache, [string]$nature, [string]$note) {
    if ($fin -le $debut) { return }
    New-Item -ItemType Directory -Force $dossierDonnees | Out-Null
    if (-not (Test-Path $fichierManuel)) {
        [IO.File]::AppendAllText($fichierManuel, "Debut;Fin;Tache;Nature;Note`r`n", $utf8Bom)
    }
    $q = { param($s) '"' + ([string]$s -replace '[\r\n]+', ' ').Replace('"', '""') + '"' }
    $ligne = @($debut.ToString('yyyy-MM-ddTHH:mm:ss'), $fin.ToString('yyyy-MM-ddTHH:mm:ss'),
        (& $q $tache), (& $q $nature), (& $q $note)) -join ';'
    [IO.File]::AppendAllText($fichierManuel, $ligne + "`r`n", $utf8Bom)
}

# Saisies terminées + celle en cours (arrêtée à maintenant)
function Read-SaisiesManuelles {
    $liste = New-Object System.Collections.Generic.List[object]
    if (Test-Path $fichierManuel) {
        foreach ($m in ([IO.File]::ReadAllText($fichierManuel, [Text.Encoding]::UTF8) | ConvertFrom-Csv -Delimiter ';')) {
            if (-not $m.Debut) { continue }
            $liste.Add([pscustomobject]@{
                Debut = [datetime]::ParseExact($m.Debut, 'yyyy-MM-ddTHH:mm:ss', $null)
                Fin   = [datetime]::ParseExact($m.Fin, 'yyyy-MM-ddTHH:mm:ss', $null)
                # Pause, toilettes : toutes regroupées dans la catégorie "Pauses"
                Tache = if ($naturesPause -contains $m.Nature) { $categoriePause } else { $m.Tache }
                Nature = $m.Nature; Note = $m.Note; EnCours = $false
            })
        }
    }
    $c = Read-EnCours
    if ($c) {
        $liste.Add([pscustomobject]@{ Debut = $c.Debut; Fin = (Get-Date); Tache = $c.Tache; Nature = $c.Nature; Note = $c.Note; EnCours = $true })
    }
    return $liste
}

# ---------- Projet choisi à la main ("je travaille maintenant sur…") ----------
# Pendant une période déclarée, tout le temps actif sur l'ordinateur va à ce projet,
# quelle que soit la fenêtre. Les périodes closes sont dans projets.csv, la période ouverte
# dans projet-en-cours.json.
$fichierProjets = Join-Path $dossierDonnees 'projets.csv'
$fichierProjetEnCours = Join-Path $dossierDonnees 'projet-en-cours.json'

function Read-ProjetEnCours {
    if (-not (Test-Path $fichierProjetEnCours)) { return $null }
    try {
        $j = [IO.File]::ReadAllText($fichierProjetEnCours, [Text.Encoding]::UTF8) | ConvertFrom-Json
        return [pscustomobject]@{ Debut = [datetime]::ParseExact($j.Debut, 'yyyy-MM-ddTHH:mm:ss', $null); Projet = $j.Projet }
    } catch { return $null }
}

# Change de projet maintenant ($projet vide = revenir au classement automatique)
function Set-ProjetEnCours([string]$projet, [datetime]$quand = (Get-Date)) {
    $c = Read-ProjetEnCours
    if ($c -and $c.Projet -eq $projet) { return }
    if ($c -and $quand -gt $c.Debut) {
        New-Item -ItemType Directory -Force $dossierDonnees | Out-Null
        if (-not (Test-Path $fichierProjets)) { [IO.File]::AppendAllText($fichierProjets, "Debut;Fin;Projet`r`n", $utf8Bom) }
        $ligne = '{0};{1};"{2}"' -f $c.Debut.ToString('yyyy-MM-ddTHH:mm:ss'), $quand.ToString('yyyy-MM-ddTHH:mm:ss'), $c.Projet.Replace('"', '""')
        [IO.File]::AppendAllText($fichierProjets, $ligne + "`r`n", $utf8Bom)
    }
    if ($projet) {
        $o = [ordered]@{ Debut = $quand.ToString('yyyy-MM-ddTHH:mm:ss'); Projet = $projet }
        [IO.File]::WriteAllText($fichierProjetEnCours, ($o | ConvertTo-Json), $utf8Bom)
    } else {
        Remove-Item -LiteralPath $fichierProjetEnCours -ErrorAction SilentlyContinue
    }
}

function Read-PeriodesProjet {
    $liste = New-Object System.Collections.Generic.List[object]
    if (Test-Path $fichierProjets) {
        foreach ($p in ([IO.File]::ReadAllText($fichierProjets, [Text.Encoding]::UTF8) | ConvertFrom-Csv -Delimiter ';')) {
            if (-not $p.Debut) { continue }
            $liste.Add([pscustomobject]@{
                Debut = [datetime]::ParseExact($p.Debut, 'yyyy-MM-ddTHH:mm:ss', $null)
                Fin = [datetime]::ParseExact($p.Fin, 'yyyy-MM-ddTHH:mm:ss', $null); Projet = $p.Projet })
        }
    }
    $c = Read-ProjetEnCours
    if ($c) { $liste.Add([pscustomobject]@{ Debut = $c.Debut; Fin = (Get-Date).AddMinutes(1); Projet = $c.Projet }) }
    return $liste
}

# Projet déclaré à un instant donné (ou $null)
function Get-ProjetDeclare([datetime]$instant, $periodes) {
    foreach ($p in $periodes) { if ($instant -gt $p.Debut -and $instant -le $p.Fin) { return $p.Projet } }
    return $null
}

# ---------- Lecture des relevés ----------
# Renvoie les échantillons actifs de la période. Une saisie manuelle remplace ce que
# l'ordinateur a enregistré pendant ce temps-là (on parlait, on ne travaillait pas sur la fenêtre ouverte).
function Read-Echantillons([datetime]$Debut, [datetime]$Fin, [int]$SeuilInactif = 900) {
    Update-ReglesSuivi
    $Debut = $Debut.Date; $Fin = $Fin.Date
    $manuels = @(Read-SaisiesManuelles | Where-Object { $_.Fin.Date -ge $Debut -and $_.Debut.Date -le $Fin })
    $periodes = @(Read-PeriodesProjet | Where-Object { $_.Fin.Date -ge $Debut -and $_.Debut.Date -le $Fin })

    $echantillons = New-Object System.Collections.Generic.List[object]
    for ($j = $Debut; $j -le $Fin; $j = $j.AddDays(1)) {
        $f = Join-Path $dossierDonnees ($j.ToString('yyyy-MM-dd') + '.csv')
        if (-not (Test-Path $f)) { continue }
        # Copie en mémoire : le fichier du jour est en cours d'écriture
        $contenu = [IO.File]::ReadAllText($f, [Text.Encoding]::UTF8)
        $duJour = @($manuels | Where-Object { $_.Debut.Date -le $j -and $_.Fin.Date -ge $j })
        foreach ($e in ($contenu | ConvertFrom-Csv -Delimiter ';')) {
            if (-not $e.Horodatage) { continue }
            $passif = $processusPassifs -contains $e.Processus
            $actif = ($e.Verrouille -eq '0') -and ($passif -or [int]$e.Inactif_s -lt $SeuilInactif)
            if (-not $actif) { continue }
            $t = [datetime]::ParseExact($e.Horodatage, 'yyyy-MM-ddTHH:mm:ss', $null)
            $couvert = $false
            foreach ($m in $duJour) { if ($t -gt $m.Debut -and $t -le $m.Fin) { $couvert = $true; break } }
            if ($couvert) { continue }
            $declare = if ($periodes.Count) { Get-ProjetDeclare $t $periodes } else { $null }
            $echantillons.Add([pscustomobject]@{
                Instant = $t; Jour = $t.Date; Duree = [int]$e.Duree_s
                Processus = $e.Processus; Titre = $e.Titre
                Tache = if ($declare) { $declare } else { Get-Tache $e.Processus $e.Titre $t.Date }
                Appli = Get-NomApplication $e.Processus
                Manuel = $false
            })
        }
    }
    # Les saisies manuelles, coupées à minuit si besoin
    foreach ($m in $manuels) {
        if ($naturesHorsTravail -contains $m.Nature) { continue }   # personnel : pas du temps de travail
        $d = $m.Debut
        while ($d -lt $m.Fin) {
            $f = if ($m.Fin -lt $d.Date.AddDays(1)) { $m.Fin } else { $d.Date.AddDays(1).AddSeconds(-1) }
            if ($d.Date -ge $Debut -and $d.Date -le $Fin) {
                $nature = if ($m.Nature) { $m.Nature } else { 'Hors ordinateur' }
                $echantillons.Add([pscustomobject]@{
                    Instant = $f; Jour = $d.Date; Duree = [int]($f - $d).TotalSeconds
                    Processus = '(saisie manuelle)'; Titre = (@($nature, $m.Note) | Where-Object { $_ }) -join ' : '
                    Tache = $m.Tache
                    Appli = $nature
                    Manuel = $true
                })
            }
            $d = $d.Date.AddDays(1)
        }
    }
    # À appeler sous la forme @(Read-Echantillons ...)
    return ($echantillons | Sort-Object Instant)
}

function Format-Duree([double]$s) {
    $m = [int][Math]::Round($s / 60)
    '{0}:{1:00}' -f [Math]::Floor($m / 60), ($m % 60)
}
