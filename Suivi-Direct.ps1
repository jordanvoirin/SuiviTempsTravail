# Suivi-Direct.ps1 — icône près de l'horloge : temps de la journée en direct,
# et saisie des discussions / réunions / téléphones qui ne se voient pas sur l'ordinateur.
#
#  - Survol de l'icône : total du jour et tâche en cours.
#  - Clic gauche : fenêtre "Aujourd'hui" (temps par tâche, mis à jour en continu).
#  - Clic droit : démarrer / terminer une discussion, saisir une discussion passée, rapports.
#  - Au retour d'une absence (>= 15 min sans clavier ni souris), une fenêtre demande
#    ce que c'était : discussion sur un projet, réunion… ou simple pause.
# Les saisies vont dans donnees\manuel.csv et remplacent, pour ces périodes, ce que
# l'ordinateur a enregistré. Le rapport HTML en tient compte.

param(
    [int]$SeuilAbsence = 900,     # secondes sans clavier/souris = absent (même valeur que le rapport)
    [int]$SeuilQuestion = 300,    # absence à partir de laquelle on demande ce que c'était (toilettes, discussion…)
    [int]$AbsenceMax = 14400,     # au-delà (nuit, veille), on ne pose pas la question
    [switch]$AfficherAuDemarrage  # ouvre la fenêtre "Aujourd'hui" dès le lancement
)

$ErrorActionPreference = 'Continue'
$mutex = New-Object System.Threading.Mutex($false, 'Local\SuiviTemps-Direct')
# Si l'icône tourne déjà, un nouveau lancement (raccourci du menu Démarrer) lui demande
# d'afficher la fenêtre "Aujourd'hui", puis s'arrête.
$signalAfficher = New-Object System.Threading.EventWaitHandle($false, 'AutoReset', 'Local\SuiviTemps-Direct-Afficher')
# (un verrou "abandonné" par une instance arrêtée de force nous revient : on continue)
$libre = try { $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $true }
if (-not $libre) { [void]$signalAfficher.Set(); exit }

Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
. (Join-Path $PSScriptRoot 'Commun.ps1')
New-Item -ItemType Directory -Force $dossierDonnees | Out-Null
$journal = Join-Path $dossierDonnees 'erreurs-direct.log'
function Write-Erreur($err) {
    try { [IO.File]::AppendAllText($journal, "$((Get-Date).ToString('s')) $err`r`n") } catch { }
}

Add-Type @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class SuiviDirectWin32 {
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [StructLayout(LayoutKind.Sequential)] struct LASTINPUTINFO { public uint cbSize; public uint dwTime; }
    [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref LASTINPUTINFO p);
    public static int IdleSeconds() {
        LASTINPUTINFO l = new LASTINPUTINFO();
        l.cbSize = (uint)Marshal.SizeOf(l);
        if (!GetLastInputInfo(ref l)) return 0;
        return (int)(((uint)Environment.TickCount - l.dwTime) / 1000);
    }
    public static string Title(IntPtr h) {
        StringBuilder sb = new StringBuilder(1024);
        GetWindowText(h, sb, 1024);
        return sb.ToString();
    }
}
"@

# ---------- État ----------
$script:jourCourant = (Get-Date).Date
$script:auto = New-Object System.Collections.Generic.List[object]   # échantillons actifs du jour
$script:position = 0L                                               # octets du relevé déjà lus
$script:totaux = $null
$script:tacheCourante = ''
$script:absentDepuis = $null
$script:dialogue = $false
$script:dernierRappel = Get-Date
$script:rappelProjet = $null
$script:tick = 0
$script:proposees = $null
$script:proposeesDate = [datetime]::MinValue
$monPid = $PID
$colonnes = 'Horodatage', 'Duree_s', 'Processus', 'Titre', 'Inactif_s', 'Verrouille'

# ---------- Lecture incrémentale du relevé du jour ----------
function Update-Releve {
    $auj = (Get-Date).Date
    $avant = $script:reglesDate
    Update-ReglesSuivi
    if ($auj -ne $script:jourCourant -or $avant -ne $script:reglesDate) {
        # Nouveau jour ou règles modifiées : on relit tout
        $script:jourCourant = $auj; $script:auto.Clear(); $script:position = 0L
    }
    $f = Join-Path $dossierDonnees ($auj.ToString('yyyy-MM-dd') + '.csv')
    if (-not (Test-Path $f)) { return }
    $fs = [IO.File]::Open($f, 'Open', 'Read', 'ReadWrite')
    try {
        if ($fs.Length -le $script:position) { return }
        $fs.Position = $script:position
        $octets = New-Object byte[] ($fs.Length - $script:position)
        $lu = $fs.Read($octets, 0, $octets.Length)
    } finally { $fs.Dispose() }
    $fin = [Array]::LastIndexOf($octets, [byte]10, $lu - 1)
    if ($fin -lt 0) { return }   # pas encore de ligne complète
    $debut = 0
    if ($script:position -eq 0 -and $lu -ge 3 -and $octets[0] -eq 0xEF -and $octets[1] -eq 0xBB -and $octets[2] -eq 0xBF) { $debut = 3 }
    $texte = [Text.Encoding]::UTF8.GetString($octets, $debut, $fin + 1 - $debut)
    $script:position += $fin + 1

    $lignes = $texte -split "`r?`n" | Where-Object { $_ -and -not $_.StartsWith('Horodatage') }
    if (-not $lignes) { return }
    foreach ($e in ($lignes | ConvertFrom-Csv -Delimiter ';' -Header $colonnes)) {
        $passif = $processusPassifs -contains $e.Processus
        if ($e.Verrouille -ne '0' -or (-not $passif -and [int]$e.Inactif_s -ge $SeuilAbsence)) { continue }
        $t = [datetime]::ParseExact($e.Horodatage, 'yyyy-MM-ddTHH:mm:ss', $null)
        $script:auto.Add([pscustomobject]@{ Instant = $t; Duree = [int]$e.Duree_s; Tache = (Get-Tache $e.Processus $e.Titre $auj) })
    }
}

# Totaux du jour : relevé automatique, sauf les périodes couvertes par une saisie manuelle
function Get-TotauxJour {
    $j0 = $script:jourCourant; $j1 = $j0.AddDays(1)
    $manuels = @(Read-SaisiesManuelles | Where-Object { $_.Fin -gt $j0 -and $_.Debut -lt $j1 })
    $periodes = @(Read-PeriodesProjet | Where-Object { $_.Fin -gt $j0 -and $_.Debut -lt $j1 })
    $parTache = @{}; $total = 0; $horsPC = 0
    foreach ($e in $script:auto) {
        $couvert = $false
        foreach ($m in $manuels) { if ($e.Instant -gt $m.Debut -and $e.Instant -le $m.Fin) { $couvert = $true; break } }
        if ($couvert) { continue }
        $declare = if ($periodes.Count) { Get-ProjetDeclare $e.Instant $periodes } else { $null }
        $projet = if ($declare) { $declare } else { Get-Projet $e.Tache }
        $parTache[$projet] += $e.Duree; $total += $e.Duree
    }
    foreach ($m in $manuels) {
        if ($naturesHorsTravail -contains $m.Nature) { continue }   # personnel : pas du temps de travail
        $d = if ($m.Debut -lt $j0) { $j0 } else { $m.Debut }
        $f = if ($m.Fin -gt $j1) { $j1 } else { $m.Fin }
        $s = ($f - $d).TotalSeconds
        $parTache[(Get-Projet $m.Tache)] += $s; $total += $s; $horsPC += $s
    }
    [pscustomobject]@{ ParTache = $parTache; Total = $total; HorsPC = $horsPC }
}

# Tâches proposées dans les fenêtres de saisie : saisies récentes, puis tâches des 14 derniers jours
function Get-TachesProposees {
    if ($script:proposees -and ((Get-Date) - $script:proposeesDate).TotalMinutes -lt 30) { return $script:proposees }
    Update-ReglesSuivi
    $poids = @{}
    for ($i = 0; $i -lt 14; $i++) {
        $jour = (Get-Date).Date.AddDays(-$i)
        $f = Join-Path $dossierDonnees ($jour.ToString('yyyy-MM-dd') + '.csv')
        if (-not (Test-Path $f)) { continue }
        # Regroupe les lignes identiques (processus + titre) avant de les classer : bien plus rapide
        $compte = @{}
        foreach ($l in [IO.File]::ReadAllLines($f, [Text.Encoding]::UTF8)) {
            $m = [regex]::Match($l, '^[^;]*;[^;]*;(.*);\d+;\d$')
            if ($m.Success) { $compte[$m.Groups[1].Value] += 1 }
        }
        if ($compte.Count -eq 0) { continue }
        $cles = @($compte.Keys)
        $objets = @($cles | ConvertFrom-Csv -Delimiter ';' -Header 'P', 'T')
        for ($k = 0; $k -lt $cles.Count; $k++) {
            $t = Get-Tache $objets[$k].P $objets[$k].T $jour
            $poids[$t] += $compte[$cles[$k]]
        }
    }
    # Projets choisis récemment (icône ou discussions) en premier
    $choisis = @(Read-PeriodesProjet) + @(Read-SaisiesManuelles | Select-Object Debut, @{ n = 'Projet'; e = { $_.Tache } })
    $recentes = @($choisis | Sort-Object Debut -Descending | ForEach-Object Projet | Select-Object -Unique -First 8)
    $autres = @($poids.GetEnumerator() | Sort-Object Value -Descending | ForEach-Object Key)
    $liste = @($recentes + $autres + @('Admin', 'Interne / divers')) |
        Where-Object { $_ -and (Get-Projet $_) -ne $sansProjet -and $naturesHorsTravail -notcontains $_ -and $naturesPause -notcontains $_ -and $_ -ne $categoriePause } |
        Select-Object -Unique
    $script:proposees = $liste
    $script:proposeesDate = Get-Date
    return $liste
}

function Get-TacheActive {
    $pc = Read-ProjetEnCours
    if ($pc) { return $pc.Projet }
    $h =[SuiviDirectWin32]::GetForegroundWindow()
    if ($h -eq [IntPtr]::Zero) { return $script:tacheCourante }
    $procId = [uint32]0
    [void][SuiviDirectWin32]::GetWindowThreadProcessId($h, [ref]$procId)
    if ($procId -eq $monPid) { return $script:tacheCourante }   # nos propres fenêtres
    $titre = [SuiviDirectWin32]::Title($h)
    $proc = try { (Get-Process -Id $procId -ErrorAction Stop).ProcessName } catch { '' }
    return (Get-Projet (Get-Tache $proc $titre (Get-Date).Date))
}

# ---------- Icônes ----------
function New-Icone([System.Drawing.Color]$couleur) {
    $bmp = New-Object System.Drawing.Bitmap 32, 32
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = 'AntiAlias'
    $g.FillEllipse((New-Object System.Drawing.SolidBrush $couleur), 1, 1, 30, 30)
    $pen = New-Object System.Drawing.Pen([System.Drawing.Color]::White, 3.5)
    $pen.StartCap = 'Round'; $pen.EndCap = 'Round'
    $g.DrawLine($pen, 16, 16, 16, 7)
    $g.DrawLine($pen, 16, 16, 23, 19)
    $g.Dispose()
    [System.Drawing.Icon]::FromHandle($bmp.GetHicon())
}
# ---------- Charte Triform ----------
$cVert = [System.Drawing.ColorTranslator]::FromHtml('#85BD3F')
$cVertFonce = [System.Drawing.ColorTranslator]::FromHtml('#6F9E35')
$cBleu = [System.Drawing.ColorTranslator]::FromHtml('#0E4582')
$cBleuFonce = [System.Drawing.ColorTranslator]::FromHtml('#0A315D')
$cGris = [System.Drawing.ColorTranslator]::FromHtml('#95999B')
$cFond = [System.Drawing.ColorTranslator]::FromHtml('#F6F6F6')
$cTexte = [System.Drawing.ColorTranslator]::FromHtml('#121212')
$cTexte2 = [System.Drawing.ColorTranslator]::FromHtml('#5F6366')
$cOrange = [System.Drawing.ColorTranslator]::FromHtml('#F47230')

$iconeAuto = New-Icone $cBleu          # classement automatique
$iconeProjet = New-Icone $cVertFonce   # projet choisi
$iconeDiscussion = New-Icone $cOrange  # discussion en cours

# Montserrat (police Triform) si elle est installée, sinon Segoe UI
$famille = if ((New-Object System.Drawing.Text.InstalledFontCollection).Families | Where-Object Name -eq 'Montserrat') { 'Montserrat' } else { 'Segoe UI' }
$police = New-Object System.Drawing.Font($famille, 9)
$policeGras = New-Object System.Drawing.Font($famille, 10, [System.Drawing.FontStyle]::Bold)
$policeTitre = New-Object System.Drawing.Font($famille, 11, [System.Drawing.FontStyle]::Bold)

function Set-BoutonPrincipal($b) {
    $b.FlatStyle = 'Flat'; $b.BackColor = $cVert; $b.ForeColor = [System.Drawing.Color]::White
    $b.FlatAppearance.BorderSize = 0; $b.FlatAppearance.MouseOverBackColor = $cVertFonce
    $b.Font = New-Object System.Drawing.Font($famille, 9, [System.Drawing.FontStyle]::Bold); $b.Cursor = 'Hand'
}
function Set-BoutonSecondaire($b) {
    $b.FlatStyle = 'Flat'; $b.BackColor = [System.Drawing.Color]::White; $b.ForeColor = $cBleu
    $b.FlatAppearance.BorderColor = $cGris; $b.FlatAppearance.MouseOverBackColor = [System.Drawing.ColorTranslator]::FromHtml('#EEF3E6')
    $b.Cursor = 'Hand'
}

# ---------- Fenêtre de saisie ----------
# Mode : demarrer | apres | absence | terminer
function Show-Saisie([string]$mode, [datetime]$debut, [datetime]$fin, [string]$tache = '', [string]$nature = 'Discussion', [string]$note = '', [string]$message = '') {
    $script:dialogue = $true
    try {
        $f = New-Object System.Windows.Forms.Form
        $f.Text = switch ($mode) { 'demarrer' { 'Démarrer une discussion / réunion' } 'apres' { 'Saisir une discussion passée' } 'absence' { 'De retour ?' } 'terminer' { 'Terminer la discussion' } }
        $f.Font = $police; $f.FormBorderStyle = 'FixedDialog'; $f.MaximizeBox = $false; $f.MinimizeBox = $false
        $f.StartPosition = 'CenterScreen'; $f.TopMost = $true; $f.ClientSize = New-Object System.Drawing.Size(430, 268)
        $f.Icon = if ($mode -eq 'absence') { $iconeAuto } else { $iconeDiscussion }
        $f.BackColor = [System.Drawing.Color]::White; $f.ForeColor = $cTexte

        $y = 12
        if ($message) {
            $lm = New-Object System.Windows.Forms.Label
            $lm.Text = $message; $lm.SetBounds(14, $y, 404, 40); $lm.Font = $policeGras; $lm.ForeColor = $cBleu
            $f.Controls.Add($lm); $y += 46
        } else { $f.ClientSize = New-Object System.Drawing.Size(430, 222) }

        $ajouterLibelle = { param($texte, $yy) $l = New-Object System.Windows.Forms.Label; $l.Text = $texte; $l.SetBounds(14, $yy + 3, 110, 20); $l.ForeColor = $cTexte2; $f.Controls.Add($l) }

        & $ajouterLibelle 'Projet' $y
        $cbTache = New-Object System.Windows.Forms.ComboBox
        $cbTache.DropDownStyle = 'DropDown'; $cbTache.SetBounds(128, $y, 290, 24)
        $cbTache.AutoCompleteMode = 'SuggestAppend'; $cbTache.AutoCompleteSource = 'ListItems'
        $cbTache.MaxDropDownItems = 15
        foreach ($t in (Get-TachesProposees)) { [void]$cbTache.Items.Add($t) }
        $cbTache.Text = $tache
        $f.Controls.Add($cbTache); $y += 34

        & $ajouterLibelle 'Nature' $y
        $cbNature = New-Object System.Windows.Forms.ComboBox
        $cbNature.DropDownStyle = 'DropDownList'; $cbNature.SetBounds(128, $y, 180, 24)
        foreach ($n in 'Discussion', 'Réunion', 'Téléphone', 'Autre hors ordinateur') { [void]$cbNature.Items.Add($n) }
        $cbNature.SelectedItem = if ($cbNature.Items.Contains($nature)) { $nature } else { 'Discussion' }
        $f.Controls.Add($cbNature); $y += 34

        & $ajouterLibelle 'Note (facultatif)' $y
        $tbNote = New-Object System.Windows.Forms.TextBox
        $tbNote.SetBounds(128, $y, 290, 24); $tbNote.Text = $note
        $f.Controls.Add($tbNote); $y += 34

        & $ajouterLibelle 'De' $y
        $dpDebut = New-Object System.Windows.Forms.DateTimePicker
        $dpDebut.Format = 'Custom'; $dpDebut.CustomFormat = 'HH:mm'; $dpDebut.ShowUpDown = $true
        $dpDebut.SetBounds(128, $y, 70, 24); $dpDebut.Value = $debut
        $f.Controls.Add($dpDebut)
        $dpFin = New-Object System.Windows.Forms.DateTimePicker
        $dpFin.Format = 'Custom'; $dpFin.CustomFormat = 'HH:mm'; $dpFin.ShowUpDown = $true
        $dpFin.SetBounds(240, $y, 70, 24); $dpFin.Value = $fin
        $la = New-Object System.Windows.Forms.Label; $la.Text = 'à'; $la.SetBounds(212, $y + 3, 20, 20)
        if ($mode -eq 'demarrer') {
            $li = New-Object System.Windows.Forms.Label; $li.Text = '(tu peux avancer l''heure si ça a commencé plus tôt)'
            $li.ForeColor = $cGris; $li.SetBounds(206, $y + 3, 220, 34)
            $f.Controls.Add($li)
        } else { $f.Controls.Add($la); $f.Controls.Add($dpFin) }
        $y += 44

        $bOk = New-Object System.Windows.Forms.Button
        $bOk.Text = switch ($mode) { 'demarrer' { 'Démarrer' } 'terminer' { 'Terminer' } default { 'Enregistrer' } }
        $bOk.SetBounds(128, $y, 110, 32); Set-BoutonPrincipal $bOk
        $bAnnuler = New-Object System.Windows.Forms.Button
        $bAnnuler.Text = if ($mode -eq 'absence') { 'Pause / rien' } else { 'Annuler' }
        $bAnnuler.SetBounds(246, $y, 110, 32); $bAnnuler.DialogResult = 'Cancel'; Set-BoutonSecondaire $bAnnuler
        $f.Controls.Add($bOk); $f.Controls.Add($bAnnuler)
        $f.AcceptButton = $bOk; $f.CancelButton = $bAnnuler

        $bOk.add_Click({
            if (-not $cbTache.Text.Trim()) {
                [void][System.Windows.Forms.MessageBox]::Show($f, 'Indique le projet.', 'Suivi du temps'); return
            }
            if ($mode -ne 'demarrer' -and $dpFin.Value -le $dpDebut.Value) {
                [void][System.Windows.Forms.MessageBox]::Show($f, 'L''heure de fin doit être après l''heure de début.', 'Suivi du temps'); return
            }
            $f.DialogResult = 'OK'
        }.GetNewClosure())
        $f.add_Shown({ $f.Activate(); [void]$cbTache.Focus() }.GetNewClosure())

        if ($f.ShowDialog() -ne 'OK') { return $null }
        # On garde la date d'origine : seules les heures sont modifiables
        $d = $debut.Date.Add($dpDebut.Value.TimeOfDay)
        $e = $fin.Date.Add($dpFin.Value.TimeOfDay)
        return [pscustomobject]@{ Tache = $cbTache.Text.Trim(); Nature = [string]$cbNature.SelectedItem; Note = $tbNote.Text.Trim(); Debut = $d; Fin = $e }
    } finally {
        $script:dialogue = $false
    }
}

# ---------- Actions ----------
function Start-Discussion {
    if ($script:dialogue) { return }
    $c = Read-EnCours
    $r = Show-Saisie 'demarrer' (Get-Date) (Get-Date) -tache (Get-ProjetParDefaut) -message $(if ($c) { "La discussion « $($c.Tache) » en cours sera terminée." } else { '' })
    if (-not $r) { return }
    if ($c) { Add-SaisieManuelle $c.Debut $r.Debut $c.Tache $c.Nature $c.Note }
    if ($r.Debut -gt (Get-Date)) { $r.Debut = Get-Date }
    Save-EnCours $r.Debut $r.Tache $r.Nature $r.Note
    $script:dernierRappel = Get-Date
    Update-Tout
}

function Stop-Discussion {
    if ($script:dialogue) { return }
    $c = Read-EnCours
    if (-not $c) { return }
    $r = Show-Saisie 'terminer' $c.Debut (Get-Date) $c.Tache $c.Nature $c.Note
    if (-not $r) { return }
    Add-SaisieManuelle $r.Debut $r.Fin $r.Tache $r.Nature $r.Note
    Clear-EnCours
    Update-Tout
}

function Add-DiscussionPassee {
    if ($script:dialogue) { return }
    $r = Show-Saisie 'apres' ((Get-Date).AddMinutes(-15)) (Get-Date) -tache (Get-ProjetParDefaut)
    if (-not $r) { return }
    Add-SaisieManuelle $r.Debut $r.Fin $r.Tache $r.Nature $r.Note
    Update-Tout
}

function Test-Absence {
    $idle = [SuiviDirectWin32]::IdleSeconds()
    if ($idle -ge $SeuilQuestion) {
        if (-not $script:absentDepuis) { $script:absentDepuis = (Get-Date).AddSeconds(-$idle) }
        return
    }
    if (-not $script:absentDepuis -or $idle -gt 30) { return }
    $debut = $script:absentDepuis
    $fin = (Get-Date).AddSeconds(-$idle)
    $script:absentDepuis = $null
    $duree = ($fin - $debut).TotalSeconds
    if ($duree -gt $AbsenceMax -or $debut.Date -ne $fin.Date) { return }   # nuit, veille
    if (Read-EnCours) { return }                                          # déjà compté comme discussion
    if ($script:dialogue) { return }
    $r = Show-Absence $debut $fin
    if ($r) { Add-SaisieManuelle $r.Debut $r.Fin $r.Tache $r.Nature ''; Update-Tout }
}

# Fenêtre "De retour" : un clic pour dire ce qu'était l'absence.
# Discussion / réunion / téléphone comptent sur le projet choisi ; pause, toilettes, personnel ne comptent pas.
function Show-Absence([datetime]$debut, [datetime]$fin) {
    $script:dialogue = $true
    try {
        $f = New-Object System.Windows.Forms.Form
        $f.Text = 'De retour ?'; $f.Font = $police; $f.FormBorderStyle = 'FixedDialog'; $f.MaximizeBox = $false; $f.MinimizeBox = $false
        $f.StartPosition = 'CenterScreen'; $f.TopMost = $true; $f.ShowInTaskbar = $true; $f.Icon = $iconeAuto
        $f.BackColor = [System.Drawing.Color]::White; $f.ForeColor = $cTexte
        $f.ClientSize = New-Object System.Drawing.Size(470, 338)

        $entete = New-Object System.Windows.Forms.Label
        $entete.SetBounds(0, 0, 470, 54); $entete.BackColor = $cBleu; $entete.ForeColor = [System.Drawing.Color]::White
        $entete.Font = $policeTitre; $entete.TextAlign = 'MiddleLeft'; $entete.Padding = New-Object System.Windows.Forms.Padding(14, 0, 0, 0)
        $entete.Text = "Absent de $($debut.ToString('HH:mm')) à $($fin.ToString('HH:mm')) ($(Format-Duree ($fin - $debut).TotalSeconds))"
        $filetA = New-Object System.Windows.Forms.Panel; $filetA.SetBounds(0, 54, 470, 4); $filetA.BackColor = $cVert
        $f.Controls.AddRange(@($entete, $filetA))

        $titre = { param($texte, $yy) $l = New-Object System.Windows.Forms.Label; $l.Text = $texte; $l.SetBounds(14, $yy, 440, 20)
            $l.Font = $policeGras; $l.ForeColor = $cBleu; $f.Controls.Add($l) }

        # --- Travail ---
        & $titre 'Travail' 70
        $lp = New-Object System.Windows.Forms.Label; $lp.Text = 'Projet'; $lp.ForeColor = $cTexte2; $lp.SetBounds(14, 99, 60, 20)
        $cb = New-Object System.Windows.Forms.ComboBox
        $cb.DropDownStyle = 'DropDown'; $cb.SetBounds(78, 96, 376, 24); $cb.MaxDropDownItems = 15
        $cb.AutoCompleteMode = 'SuggestAppend'; $cb.AutoCompleteSource = 'ListItems'
        foreach ($t in (Get-TachesProposees)) { [void]$cb.Items.Add($t) }
        $cb.Text = Get-ProjetParDefaut
        $f.Controls.AddRange(@($lp, $cb))

        $choix = @{ Nature = $null }
        # Boutons créés ici même (et non dans un sous-bloc) pour que le clic retrouve $cb, $f et $choix
        $boutons = @(
            @('Discussion avec un collègue', 'Discussion', 14, 130, 182, $true),
            @('Réunion', 'Réunion', 202, 130, 124, $true),
            @('Téléphone', 'Téléphone', 332, 130, 122, $true),
            @('Pause', 'Pause', 14, 212, 142, $false),
            @('Toilettes', 'Toilettes', 163, 212, 142, $false),
            @('Personnel', 'Personnel', 312, 212, 142, $false))
        $horsTravail = $naturesPause + $naturesHorsTravail   # boutons qui n'exigent pas de projet
        foreach ($def in $boutons) {
            $b = New-Object System.Windows.Forms.Button
            $b.Text = $def[0]; $b.Tag = $def[1]; $b.SetBounds($def[2], $def[3], $def[4], 40)
            if ($def[5]) { Set-BoutonPrincipal $b } else { Set-BoutonSecondaire $b }
            $b.add_Click({
                param($s, $e)
                if ($horsTravail -notcontains $s.Tag -and -not $cb.Text.Trim()) {
                    [void][System.Windows.Forms.MessageBox]::Show($f, 'Choisis le projet dont il était question.', 'Suivi du temps'); [void]$cb.Focus(); return
                }
                $choix.Nature = [string]$s.Tag; $f.DialogResult = 'OK'
            }.GetNewClosure())
            $f.Controls.Add($b)
        }
        & $titre 'Pause (comptée à part)  ·  Personnel (non compté)' 186
        # --- Heures et "ignorer" ---
        $sep = New-Object System.Windows.Forms.Panel; $sep.SetBounds(14, 268, 440, 1); $sep.BackColor = [System.Drawing.ColorTranslator]::FromHtml('#E4E4E4')
        $ld = New-Object System.Windows.Forms.Label; $ld.Text = 'De'; $ld.ForeColor = $cTexte2; $ld.SetBounds(14, 287, 24, 20)
        $dpDebut = New-Object System.Windows.Forms.DateTimePicker
        $dpDebut.Format = 'Custom'; $dpDebut.CustomFormat = 'HH:mm'; $dpDebut.ShowUpDown = $true; $dpDebut.SetBounds(40, 284, 66, 24); $dpDebut.Value = $debut
        $la = New-Object System.Windows.Forms.Label; $la.Text = 'à'; $la.ForeColor = $cTexte2; $la.SetBounds(112, 287, 14, 20)
        $dpFin = New-Object System.Windows.Forms.DateTimePicker
        $dpFin.Format = 'Custom'; $dpFin.CustomFormat = 'HH:mm'; $dpFin.ShowUpDown = $true; $dpFin.SetBounds(128, 284, 66, 24); $dpFin.Value = $fin
        $ign = New-Object System.Windows.Forms.Button
        $ign.Text = 'Ignorer'; $ign.SetBounds(354, 280, 100, 32); $ign.DialogResult = 'Cancel'; Set-BoutonSecondaire $ign
        $f.Controls.AddRange(@($sep, $ld, $dpDebut, $la, $dpFin, $ign))
        $f.CancelButton = $ign
        $aide = New-Object System.Windows.Forms.ToolTip
        $aide.SetToolTip($ign, 'Laisser tel quel : le temps reste attribué à la fenêtre qui était ouverte')

        $f.add_Shown({ $f.Activate() }.GetNewClosure())
        if ($f.ShowDialog() -ne 'OK' -or -not $choix.Nature) { return $null }
        $d = $debut.Date.Add($dpDebut.Value.TimeOfDay)
        $e = $fin.Date.Add($dpFin.Value.TimeOfDay)
        if ($e -le $d) { return $null }
        $tache = if ($naturesPause -contains $choix.Nature) { $categoriePause } elseif ($naturesHorsTravail -contains $choix.Nature) { $choix.Nature } else { $cb.Text.Trim() }
        return [pscustomobject]@{ Nature = $choix.Nature; Tache = $tache; Debut = $d; Fin = $e }
    } finally {
        $script:dialogue = $false
    }
}
# ---------- Projet en cours ----------
function Get-ProjetParDefaut { $p = Read-ProjetEnCours; if ($p) { $p.Projet } else { '' } }

function Switch-Projet([string]$projet) {
    Set-ProjetEnCours $projet.Trim()
    $script:proposees = $null   # le nouveau projet remonte en tête de liste
    $script:rappelProjet = (Get-Date).Date
    if ($cbProjet.Text -ne $projet.Trim()) { $cbProjet.Text = $projet.Trim() }
    Update-Tout
    $msg = if ($projet) { "Tout le temps sur l'ordinateur va maintenant à « $projet »." } else { 'Retour au classement automatique (selon les fenêtres).' }
    $notif.ShowBalloonTip(4000, 'Suivi du temps', $msg, 'None')
}

# Petite fenêtre "Je travaille sur…" pour un projet absent du sous-menu
function Show-ChoixProjet {
    if ($script:dialogue) { return }
    $script:dialogue = $true
    try {
        $f = New-Object System.Windows.Forms.Form
        $f.Text = 'Je travaille sur…'; $f.Font = $police; $f.FormBorderStyle = 'FixedDialog'
        $f.MaximizeBox = $false; $f.MinimizeBox = $false; $f.StartPosition = 'CenterScreen'; $f.TopMost = $true
        $f.ClientSize = New-Object System.Drawing.Size(400, 114); $f.Icon = $iconeProjet; $f.BackColor = [System.Drawing.Color]::White
        $l = New-Object System.Windows.Forms.Label; $l.Text = 'Projet (choisir ou taper un nouveau nom) :'; $l.SetBounds(14, 12, 370, 20); $l.ForeColor = $cBleu
        $cb = New-Object System.Windows.Forms.ComboBox
        $cb.DropDownStyle = 'DropDown'; $cb.SetBounds(14, 34, 372, 24); $cb.MaxDropDownItems = 15
        $cb.AutoCompleteMode = 'SuggestAppend'; $cb.AutoCompleteSource = 'ListItems'
        foreach ($t in (Get-TachesProposees)) { [void]$cb.Items.Add($t) }
        $cb.Text = Get-ProjetParDefaut
        $ok = New-Object System.Windows.Forms.Button; $ok.Text = 'Commencer'; $ok.SetBounds(168, 72, 106, 32); $ok.DialogResult = 'OK'; Set-BoutonPrincipal $ok
        $an = New-Object System.Windows.Forms.Button; $an.Text = 'Annuler'; $an.SetBounds(282, 72, 104, 32); $an.DialogResult = 'Cancel'; Set-BoutonSecondaire $an
        $f.Controls.AddRange(@($l, $cb, $ok, $an)); $f.AcceptButton = $ok; $f.CancelButton = $an
        $f.add_Shown({ $f.Activate(); [void]$cb.Focus(); $cb.SelectAll() }.GetNewClosure())
        $res = $f.ShowDialog()
        $choix = $cb.Text.Trim()
    } finally { $script:dialogue = $false }
    if ($res -eq 'OK' -and $choix) { Switch-Projet $choix }
}

# Remplit le sous-menu "Je travaille sur" : projets récents en un clic
function Update-SousMenuProjets {
    $miProjet.DropDownItems.Clear()
    $actuel = Get-ProjetParDefaut
    foreach ($p in (Get-TachesProposees | Select-Object -First 12)) {
        $it = New-Object System.Windows.Forms.ToolStripMenuItem($p)
        $it.Checked = ($p -eq $actuel)
        $it.add_Click({ param($s, $e) Switch-Projet $s.Text })
        [void]$miProjet.DropDownItems.Add($it)
    }
    [void]$miProjet.DropDownItems.Add('-')
    $autre = New-Object System.Windows.Forms.ToolStripMenuItem('Autre projet…')
    $autre.add_Click({ Show-ChoixProjet })
    [void]$miProjet.DropDownItems.Add($autre)
    $auto = New-Object System.Windows.Forms.ToolStripMenuItem('Aucun : classement automatique')
    $auto.Checked = -not $actuel
    $auto.add_Click({ Switch-Projet '' })
    [void]$miProjet.DropDownItems.Add($auto)
}

function Open-Rapport([string]$periode) {
    $ps = "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe"
    Start-Process $ps -WindowStyle Hidden -ArgumentList "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$(Join-Path $racineSuivi 'Rapport-Activite.ps1')`" -Periode $periode"
}

# ---------- Fenêtre "Aujourd'hui" ----------
$form = New-Object System.Windows.Forms.Form
$form.Text = "Suivi du temps – aujourd'hui"
$form.Font = $police; $form.FormBorderStyle = 'SizableToolWindow'; $form.ShowInTaskbar = $false; $form.TopMost = $true
$form.Size = New-Object System.Drawing.Size(430, 520); $form.StartPosition = 'Manual'
$form.MinimumSize = New-Object System.Drawing.Size(340, 300)
$form.BackColor = [System.Drawing.Color]::White; $form.ForeColor = $cTexte

$lblEnCours = New-Object System.Windows.Forms.Label
$lblEnCours.Dock = 'Top'; $lblEnCours.Height = 52; $lblEnCours.Font = $policeTitre
$lblEnCours.Padding = New-Object System.Windows.Forms.Padding(12, 0, 8, 0); $lblEnCours.TextAlign = 'MiddleLeft'
$lblEnCours.BackColor = $cBleu; $lblEnCours.ForeColor = [System.Drawing.Color]::White
# Filet vert sous le bandeau bleu, comme le site Triform
$filet = New-Object System.Windows.Forms.Panel; $filet.Dock = 'Top'; $filet.Height = 4; $filet.BackColor = $cVert
$lblTotal = New-Object System.Windows.Forms.Label
$lblTotal.Dock = 'Top'; $lblTotal.Height = 28; $lblTotal.ForeColor = $cTexte2; $lblTotal.TextAlign = 'MiddleLeft'
$lblTotal.Padding = New-Object System.Windows.Forms.Padding(12, 0, 8, 0)

$lv = New-Object System.Windows.Forms.ListView
$lv.View = 'Details'; $lv.FullRowSelect = $true; $lv.HeaderStyle = 'Nonclickable'; $lv.Dock = 'Fill'; $lv.BorderStyle = 'None'; $lv.ForeColor = $cTexte
[void]$lv.Columns.Add('Projet', 250)

# Barre "Projet en cours" : choisir dans la liste ou taper, puis Entrée ou "Changer"
$barreProjet = New-Object System.Windows.Forms.Panel
$barreProjet.Dock = 'Top'; $barreProjet.Height = 42; $barreProjet.BackColor = $cFond
$barreProjet.Width = $form.ClientSize.Width   # largeur réelle avant d'ancrer les contrôles
$lblProjet = New-Object System.Windows.Forms.Label; $lblProjet.Text = 'Je travaille sur :'; $lblProjet.SetBounds(10, 13, 98, 20); $lblProjet.ForeColor = $cBleu
$cbProjet = New-Object System.Windows.Forms.ComboBox
$cbProjet.DropDownStyle = 'DropDown'; $cbProjet.SetBounds(108, 9, ($form.ClientSize.Width - 240), 24); $cbProjet.MaxDropDownItems = 15
$cbProjet.AutoCompleteMode = 'SuggestAppend'; $cbProjet.AutoCompleteSource = 'ListItems'
$cbProjet.Anchor = 'Top, Left, Right'
$btnChanger = New-Object System.Windows.Forms.Button; $btnChanger.Text = 'Changer'; $btnChanger.SetBounds(($form.ClientSize.Width - 128), 7, 70, 28); $btnChanger.Anchor = 'Top, Right'
$btnAuto = New-Object System.Windows.Forms.Button; $btnAuto.Text = 'Auto'; $btnAuto.SetBounds(($form.ClientSize.Width - 54), 7, 48, 28); $btnAuto.Anchor = 'Top, Right'
Set-BoutonPrincipal $btnChanger; Set-BoutonSecondaire $btnAuto
$barreProjet.Controls.AddRange(@($lblProjet, $cbProjet, $btnChanger, $btnAuto))
$outils = New-Object System.Windows.Forms.ToolTip
$outils.SetToolTip($btnAuto, 'Aucun projet choisi : classement automatique selon les fenêtres')
$outils.SetToolTip($btnChanger, 'Tout le temps sur l''ordinateur ira à ce projet jusqu''au prochain changement')
[void]$lv.Columns.Add('Durée', 64, 'Right')
[void]$lv.Columns.Add('Part', 50, 'Right')

$pied = New-Object System.Windows.Forms.FlowLayoutPanel
$pied.Dock = 'Bottom'; $pied.Height = 46; $pied.BackColor = $cFond; $pied.Padding = New-Object System.Windows.Forms.Padding(6, 6, 6, 0)
$btnDiscussion = New-Object System.Windows.Forms.Button; $btnDiscussion.AutoSize = $true
$btnApres = New-Object System.Windows.Forms.Button; $btnApres.AutoSize = $true; $btnApres.Text = 'Saisie après coup…'
$btnRapport = New-Object System.Windows.Forms.Button; $btnRapport.AutoSize = $true; $btnRapport.Text = 'Rapport'
Set-BoutonPrincipal $btnDiscussion; Set-BoutonSecondaire $btnApres; Set-BoutonSecondaire $btnRapport
$btnDiscussion.Height = 30; $btnApres.Height = 30; $btnRapport.Height = 30
$pied.Controls.AddRange(@($btnDiscussion, $btnApres, $btnRapport))

# Ordre d'ajout = empilement inverse : bandeau bleu, filet vert, barre projet, total, liste
$form.Controls.Add($lv); $form.Controls.Add($pied); $form.Controls.Add($lblTotal); $form.Controls.Add($barreProjet); $form.Controls.Add($filet); $form.Controls.Add($lblEnCours)
$lv.BringToFront()

function Update-ListeProjetsFenetre {
    $cbProjet.BeginUpdate(); $cbProjet.Items.Clear()
    foreach ($t in (Get-TachesProposees)) { [void]$cbProjet.Items.Add($t) }
    $cbProjet.EndUpdate()
    $cbProjet.Text = Get-ProjetParDefaut
}
$btnChanger.add_Click({ if ($cbProjet.Text.Trim()) { Switch-Projet $cbProjet.Text } })
$btnAuto.add_Click({ Switch-Projet ''; $cbProjet.Text = '' })
$cbProjet.add_SelectionChangeCommitted({ if ($cbProjet.SelectedItem) { Switch-Projet ([string]$cbProjet.SelectedItem) } })
$cbProjet.add_KeyDown({ param($s, $e) if ($e.KeyCode -eq 'Return' -and $cbProjet.Text.Trim()) { $e.SuppressKeyPress = $true; Switch-Projet $cbProjet.Text } })

$btnDiscussion.add_Click({ if (Read-EnCours) { Stop-Discussion } else { Start-Discussion } })
$btnApres.add_Click({ Add-DiscussionPassee })
$btnRapport.add_Click({ Open-Rapport 'Aujourdhui' })
$form.add_FormClosing({ param($s, $e) if ($e.CloseReason -eq 'UserClosing') { $e.Cancel = $true; $s.Hide() } })

function Show-Aujourdhui {
    Update-Tout
    Update-ListeProjetsFenetre
    $zone = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
    $form.Location = New-Object System.Drawing.Point(($zone.Right - $form.Width - 12), ($zone.Bottom - $form.Height - 12))
    $form.Show(); $form.Activate()
}

# ---------- Icône ----------
$notif = New-Object System.Windows.Forms.NotifyIcon
$notif.Icon = $iconeAuto; $notif.Text = 'Suivi du temps'; $notif.Visible = $true

$menu = New-Object System.Windows.Forms.ContextMenuStrip
$menu.Font = $police
$miAujourdhui = $menu.Items.Add("Aujourd'hui…"); $miAujourdhui.Font = New-Object System.Drawing.Font('Segoe UI', 9, [System.Drawing.FontStyle]::Bold)
$miProjet = New-Object System.Windows.Forms.ToolStripMenuItem('Je travaille sur')
[void]$menu.Items.Add($miProjet)
[void]$miProjet.DropDownItems.Add('…')   # rempli à l'ouverture du menu
[void]$menu.Items.Add('-')
$miDemarrer = $menu.Items.Add('Démarrer une discussion / réunion…')
$miTerminer = $menu.Items.Add('Terminer la discussion…')
$miApres = $menu.Items.Add('Saisir une discussion passée…')
[void]$menu.Items.Add('-')
$miRapJour = $menu.Items.Add('Rapport du jour')
$miRapSem = $menu.Items.Add('Rapport de la semaine')
$miRegles = $menu.Items.Add('Règles de classement')
[void]$menu.Items.Add('-')
$miQuitter = $menu.Items.Add("Fermer l'icône")
$notif.ContextMenuStrip = $menu

$menu.add_Opening({
    try {
        $c = Read-EnCours; $miTerminer.Visible = [bool]$c; if ($c) { $miTerminer.Text = "Terminer : $($c.Tache)…" }
        $p = Get-ProjetParDefaut
        $miProjet.Text = if ($p) { "Je travaille sur : $p" } else { 'Je travaille sur…' }
        Update-SousMenuProjets
    } catch { Write-Erreur $_ }
})
$miAujourdhui.add_Click({ Show-Aujourdhui })
$miDemarrer.add_Click({ Start-Discussion })
$miTerminer.add_Click({ Stop-Discussion })
$miApres.add_Click({ Add-DiscussionPassee })
$miRapJour.add_Click({ Open-Rapport 'Aujourdhui' })
$miRapSem.add_Click({ Open-Rapport 'Semaine' })
$miRegles.add_Click({ Start-Process "$env:WINDIR\System32\notepad.exe" "`"$fichierRegles`"" })
$notif.add_MouseClick({ param($s, $e) if ($e.Button -eq 'Left') { if ($form.Visible) { $form.Hide() } else { Show-Aujourdhui } } })

# ---------- Mise à jour ----------
function Update-Affichage {
    $c = Read-EnCours
    if ($c) {
        $notif.Icon = $iconeDiscussion
        $enCours = "$($c.Nature) : $($c.Tache) depuis $($c.Debut.ToString('HH:mm')) ($(Format-Duree ((Get-Date) - $c.Debut).TotalSeconds))"
        $btnDiscussion.Text = 'Terminer la discussion'
        # Rappel toutes les heures pour ne pas laisser tourner une discussion oubliée
        if (((Get-Date) - $c.Debut).TotalMinutes -ge 60 -and ((Get-Date) - $script:dernierRappel).TotalMinutes -ge 60) {
            $notif.ShowBalloonTip(15000, 'Discussion toujours en cours ?', "$enCours`nClic droit sur l'icône pour la terminer.", 'Info')
            $script:dernierRappel = Get-Date
        }
    } else {
        $pc = Read-ProjetEnCours
        $script:tacheCourante = Get-TacheActive
        if ($pc) {
            $notif.Icon = $iconeProjet
            $enCours = "Projet : $($pc.Projet) depuis $($pc.Debut.ToString('HH:mm'))"
            # Projet choisi un jour précédent : on le signale une fois par jour
            if ($pc.Debut.Date -lt (Get-Date).Date -and $script:rappelProjet -ne (Get-Date).Date) {
                $notif.ShowBalloonTip(15000, 'Toujours sur ce projet ?', "Projet en cours depuis le $($pc.Debut.ToString('dd.MM à HH:mm')) : $($pc.Projet)`nClic droit sur l'icône > Je travaille sur, pour changer.", 'Info')
                $script:rappelProjet = (Get-Date).Date
            }
        } else {
            $notif.Icon = $iconeAuto
            $enCours = "Auto : $($script:tacheCourante)"
        }
        $btnDiscussion.Text = 'Discussion / réunion…'
    }
    $tot = $script:totaux
    $totalTxt = if ($tot) { Format-Duree $tot.Total } else { '…' }
    $texte = "Aujourd'hui $totalTxt · $enCours"
    $notif.Text = if ($texte.Length -gt 63) { $texte.Substring(0, 62) + '…' } else { $texte }

    if ($form.Visible -and $tot) {
        $lblEnCours.Text = $enCours
        $lblTotal.Text = "Total actif : $(Format-Duree $tot.Total)" + $(if ($tot.HorsPC) { " · dont $(Format-Duree $tot.HorsPC) discussions / réunions" } else { '' })
        $lv.BeginUpdate()
        $lv.Items.Clear()
        foreach ($kv in ($tot.ParTache.GetEnumerator() | Sort-Object @{ e = { Get-RangCategorie $_.Key } }, @{ e = 'Value'; Descending = $true })) {
            $it = New-Object System.Windows.Forms.ListViewItem([string]$kv.Key)
            [void]$it.SubItems.Add((Format-Duree $kv.Value))
            [void]$it.SubItems.Add($(if ($tot.Total) { '{0} %' -f [Math]::Round(100 * $kv.Value / $tot.Total) } else { '' }))
            if ($kv.Key -eq $script:tacheCourante -or ($c -and $kv.Key -eq $c.Tache)) { $it.Font = New-Object System.Drawing.Font('Segoe UI', 9, [System.Drawing.FontStyle]::Bold) }
            [void]$lv.Items.Add($it)
        }
        $lv.EndUpdate()
    }
}

function Update-Tout {
    try { Update-Releve; $script:totaux = Get-TotauxJour; Update-Affichage } catch { Write-Erreur $_ }
}

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 5000
$timer.add_Tick({
    if ($script:dialogue) { return }
    try {
        $script:tick++
        Test-Absence
        if ($script:tick % 6 -eq 0) { Update-Releve; $script:totaux = Get-TotauxJour }   # toutes les 30 s
        Update-Affichage
    } catch { Write-Erreur $_ }
})

# Écoute les demandes d'affichage venant d'un second lancement
$timerSignal = New-Object System.Windows.Forms.Timer
$timerSignal.Interval = 400
$timerSignal.add_Tick({ if ($signalAfficher.WaitOne(0) -and -not $script:dialogue) { try { Show-Aujourdhui } catch { Write-Erreur $_ } } })

Update-Tout
$timer.Start()
$timerSignal.Start()
# Lancé à la main (et non à l'ouverture de session) : on montre directement la fenêtre
if ($AfficherAuDemarrage) { Show-Aujourdhui }
$contexte = New-Object System.Windows.Forms.ApplicationContext
$miQuitter.add_Click({ $timer.Stop(); $notif.Visible = $false; $notif.Dispose(); $contexte.ExitThread() })
[System.Windows.Forms.Application]::Run($contexte)
