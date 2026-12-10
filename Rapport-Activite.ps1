# Rapport-Activite.ps1
# Lit les relevés de donnees\, classe chaque fenêtre en tâche selon regles.csv
# et produit un rapport HTML (rapports\) + un CSV récapitulatif, puis l'ouvre.
#
# Exemples :
#   .\Rapport-Activite.ps1                      # aujourd'hui
#   .\Rapport-Activite.ps1 -Periode Hier
#   .\Rapport-Activite.ps1 -Periode Semaine     # semaine en cours (lundi -> aujourd'hui)
#   .\Rapport-Activite.ps1 -Periode SemainePrecedente
#   .\Rapport-Activite.ps1 -Periode Mois
#   .\Rapport-Activite.ps1 -Debut 2026-12-01 -Fin 2026-12-05

param(
    [ValidateSet('Aujourdhui', 'Hier', 'Semaine', 'SemainePrecedente', 'Mois', 'MoisPrecedent')]
    [string]$Periode = 'Aujourdhui',
    [datetime]$Debut,
    [datetime]$Fin,
    [int]$SeuilInactif = 900,   # secondes sans clavier/souris au-delà desquelles on est "absent"
    [switch]$SansOuvrir
)

$ErrorActionPreference = 'Stop'
$racine = $PSScriptRoot
$dossierDonnees = Join-Path $racine 'donnees'
$dossierRapports = Join-Path $racine 'rapports'
New-Item -ItemType Directory -Force $dossierRapports | Out-Null

# ---------- Période ----------
$aujourdhui = (Get-Date).Date
if (-not $Debut) {
    $lundi = $aujourdhui.AddDays(-(([int]$aujourdhui.DayOfWeek + 6) % 7))
    switch ($Periode) {
        'Aujourdhui'        { $Debut = $aujourdhui; $Fin = $aujourdhui }
        'Hier'              { $Debut = $aujourdhui.AddDays(-1); $Fin = $Debut }
        'Semaine'           { $Debut = $lundi; $Fin = $aujourdhui }
        'SemainePrecedente' { $Debut = $lundi.AddDays(-7); $Fin = $lundi.AddDays(-1) }
        'Mois'              { $Debut = $aujourdhui.AddDays(1 - $aujourdhui.Day); $Fin = $aujourdhui }
        'MoisPrecedent'     { $Fin = $aujourdhui.AddDays(-$aujourdhui.Day); $Debut = $Fin.AddDays(1 - $Fin.Day) }
    }
}
if (-not $Fin) { $Fin = $Debut }
$Debut = $Debut.Date; $Fin = $Fin.Date

# ---------- Lecture (classement partagé avec l'icône temps réel) ----------
. (Join-Path $racine 'Commun.ps1')
$echantillons = @(Read-Echantillons $Debut $Fin $SeuilInactif)
# Le rapport raisonne par projet : "Tache" devient le projet, la catégorie d'origine
# (Mails, Navigateur web, Non classé…) reste dans "Detail" pour expliquer le temps sans projet.
foreach ($e in $echantillons) {
    $e | Add-Member -NotePropertyName Detail -NotePropertyValue $e.Tache
    $e.Tache = Get-Projet $e.Tache
}

# ---------- Agrégats ----------
function Format-Heures([double]$s) { ([Math]::Round($s / 3600, 2)).ToString('0.00', [Globalization.CultureInfo]::InvariantCulture) }
function Enc([string]$s) { [System.Net.WebUtility]::HtmlEncode($s) }

$total = ($echantillons | Measure-Object Duree -Sum).Sum
if (-not $total) { $total = 0 }
$parTache = $echantillons | Group-Object Tache | ForEach-Object {
    [pscustomobject]@{ Tache = $_.Name; Secondes = ($_.Group | Measure-Object Duree -Sum).Sum }
} | Sort-Object @{ e = { Get-RangCategorie $_.Tache } }, @{ e = 'Secondes'; Descending = $true }   # projets, puis pauses, puis "sans projet"
$jours = $echantillons | Group-Object { $_.Jour.ToString('yyyy-MM-dd') } | Sort-Object Name

# Couleurs : les 7 tâches principales ont une teinte fixe, le reste est regroupé en "Autres"
$teintes = @('s1', 's2', 's3', 's4', 's5', 's6', 's7')
$couleur = @{}
$i = 0
foreach ($t in $parTache) { if ($i -lt 7 -and (Get-RangCategorie $t.Tache) -eq 0) { $couleur[$t.Tache] = $teintes[$i]; $i++ } }
function Get-Couleur([string]$tache) { if ($tache -eq $categoriePause) { 'pause' } elseif ($couleur.ContainsKey($tache)) { $couleur[$tache] } else { 'autre' } }

$culture = [Globalization.CultureInfo]::GetCultureInfo('fr-CH')
$libellePeriode = if ($Debut -eq $Fin) { $Debut.ToString('dddd d MMMM yyyy', $culture) } else { $Debut.ToString('d MMM', $culture) + ' – ' + $Fin.ToString('d MMM yyyy', $culture) }

# ---------- HTML ----------
$sb = New-Object System.Text.StringBuilder
function Add([string]$s) { [void]$sb.AppendLine($s) }

Add @"
<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">
<title>Temps par projet – $(Enc $libellePeriode)</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
/* Charte Triform (triform-ea.ch) : vert #85BD3F, bleu #0E4582 / #0A315D, gris #95999B, fond #F6F6F6, texte #121212, Montserrat */
.viz-root{color-scheme:light;
 --vert:#85bd3f;--vert-fonce:#6f9e35;--vert-tres-fonce:#4f7126;--bleu:#0e4582;--bleu-fonce:#0a315d;
 --fond:#f6f6f6;--carte:#ffffff;--ligne:#e4e4e4;--gris:#95999b;--texte:#121212;--texte-2:#5f6366;
 /* Projets : vert Triform en tête, puis teintes validées (daltonisme, écart de luminosité) */
 --s1:#85bd3f;--s2:#2f6db3;--s3:#f47230;--s4:#8e6bd9;--s5:#00a3c4;--s6:#d14d8c;--s7:#f2a600;--autre:#c4c7c9;--pause:#9fb3c8}
body{margin:0;background:#f6f6f6}
.viz-root{color:var(--texte);font:14px/1.5 Montserrat,"Segoe UI",system-ui,sans-serif;min-height:100vh}
.entete{background:var(--bleu);color:#fff;padding:22px 40px 20px;border-bottom:5px solid var(--vert)}
.entete .marque{font-size:11px;letter-spacing:.18em;text-transform:uppercase;color:#cfe3b4;font-weight:600}
.entete h1{font-size:26px;margin:4px 0 2px;font-weight:700;letter-spacing:-.01em}
.entete .sub{color:#d6e0ec;margin:0;font-size:13px}
.contenu{padding:26px 40px 48px;max-width:1080px}
h2{font-size:15px;margin:34px 0 12px;font-weight:700;color:var(--bleu);text-transform:uppercase;letter-spacing:.06em;
 padding-left:10px;border-left:4px solid var(--vert)}
.sub{color:var(--texte-2)}
.tuiles{display:flex;gap:14px;flex-wrap:wrap}
.tuile{background:var(--carte);border-radius:6px;padding:14px 20px 12px;min-width:150px;border-top:4px solid var(--vert);box-shadow:0 1px 2px rgba(0,0,0,.06)}
.tuile.secondaire{border-top-color:var(--gris)}
.tuile b{display:block;font-size:26px;font-weight:700;color:var(--bleu-fonce);font-variant-numeric:tabular-nums}
.tuile span{color:var(--texte-2);font-size:12px}
table{border-collapse:collapse;width:100%;background:var(--carte);border-radius:6px;overflow:hidden;box-shadow:0 1px 2px rgba(0,0,0,.06)}
th,td{text-align:left;padding:7px 12px;border-bottom:1px solid var(--ligne);vertical-align:middle}
tr:last-child td{border-bottom:none}
th{color:var(--gris);font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.06em;background:#fbfbfb}
tbody tr:hover td,tr:hover td{background:#f3f8ec}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
tr.total td{font-weight:700;background:#f1f4f8;color:var(--bleu-fonce)}
.barre{height:12px;border-radius:0 4px 4px 0;min-width:2px}
.pastille{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:9px;vertical-align:-1px}
.frise{position:relative;height:28px;background:var(--carte);border-radius:4px;margin:5px 0 2px;box-shadow:inset 0 0 0 1px var(--ligne)}
.frise div{position:absolute;top:3px;bottom:3px;box-shadow:inset -2px 0 0 var(--carte)}
.frise div:hover{filter:brightness(.88)}
.graduation{position:relative;height:16px;color:var(--gris);font-size:11px}
.graduation span{position:absolute;transform:translateX(-50%)}
.jour{margin-bottom:16px} .jour .titre{display:flex;justify-content:space-between;font-size:13px}
.jour .titre b{color:var(--bleu-fonce)} .jour .titre b::first-letter{text-transform:uppercase} .jour .titre span{color:var(--texte-2)}
.legende{display:flex;flex-wrap:wrap;gap:4px 18px;margin:4px 0 14px;font-size:13px}
.s1{background:var(--s1)}.s2{background:var(--s2)}.s3{background:var(--s3)}.s4{background:var(--s4)}.s5{background:var(--s5)}.s6{background:var(--s6)}.s7{background:var(--s7)}.autre{background:var(--autre)}.pause{background:var(--pause)}
td.titre{max-width:620px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.note{color:var(--texte-2);font-size:12px;max-width:900px;margin:-4px 0 12px}
code{background:#eef3e6;color:var(--vert-tres-fonce);padding:1px 5px;border-radius:3px}
td.petit{font-size:12px} .discret{color:var(--texte-2)}
details{background:var(--carte);border-radius:6px;margin:6px 0;box-shadow:0 1px 2px rgba(0,0,0,.06)}
details summary{padding:9px 12px;cursor:pointer;font-weight:600}
details summary:hover{color:var(--vert-tres-fonce)}
details table{box-shadow:none;border-top:1px solid var(--ligne);border-radius:0}
.pied{color:var(--gris);font-size:11px;margin-top:40px}
</style></head><body><div class="viz-root">
<div class="entete"><div class="marque">Triform · Suivi du temps</div><h1>Temps par projet</h1>
<p class="sub">$(Enc $libellePeriode) · généré le $((Get-Date).ToString('dd.MM.yyyy à HH:mm')) · absence au-delà de $([int]($SeuilInactif/60)) min sans clavier ni souris</p></div>
<div class="contenu">
"@

if ($echantillons.Count -eq 0) {
    Add '<p>Aucune activité enregistrée sur cette période.</p>'
} else {
    $nonClasse = ($parTache | Where-Object Tache -eq $sansProjet).Secondes
    if (-not $nonClasse) { $nonClasse = 0 }
    $nbJours = @($jours).Count
    Add '<div class="tuiles">'
    Add "<div class='tuile'><b>$(Format-Duree $total)</b><span>temps actif total</span></div>"
    $horsPC = ($echantillons | Where-Object Manuel | Measure-Object Duree -Sum).Sum
    $pauses = ($echantillons | Where-Object Tache -eq $categoriePause | Measure-Object Duree -Sum).Sum
    $horsPC = ($echantillons | Where-Object { $_.Manuel -and $_.Tache -ne $categoriePause } | Measure-Object Duree -Sum).Sum
    if ($horsPC) { Add "<div class='tuile'><b>$(Format-Duree $horsPC)</b><span>dont discussions, réunions, téléphone</span></div>" }
    if ($pauses) { Add "<div class='tuile secondaire'><b>$(Format-Duree $pauses)</b><span>dont pauses et toilettes</span></div>" }
    if ($nbJours -gt 1) { Add "<div class='tuile'><b>$(Format-Duree ($total / $nbJours))</b><span>moyenne sur $nbJours jours</span></div>" }
    Add "<div class='tuile'><b>$(@($parTache | Where-Object { (Get-RangCategorie $_.Tache) -eq 0 }).Count)</b><span>projets</span></div>"
    Add "<div class='tuile secondaire'><b>$([int][Math]::Round(100 * $nonClasse / $total)) %</b><span>sans projet identifié</span></div>"
    Add '</div>'

    # --- Répartition par projet ---
    $max = ($parTache | Measure-Object Secondes -Maximum).Maximum
    Add '<h2>Répartition par projet</h2><table><tr><th>Projet</th><th class="n">Durée</th><th class="n">Heures</th><th class="n">Part</th><th style="width:40%"></th></tr>'
    foreach ($t in $parTache) {
        $c = Get-Couleur $t.Tache
        $w = [Math]::Round(100 * $t.Secondes / $max, 1).ToString([Globalization.CultureInfo]::InvariantCulture)
        $pc = [Math]::Round(100 * $t.Secondes / $total)
        Add "<tr title='$(Enc $t.Tache) : $(Format-Duree $t.Secondes) ($pc %)'><td><span class='pastille $c'></span>$(Enc $t.Tache)</td><td class='n'>$(Format-Duree $t.Secondes)</td><td class='n'>$(Format-Heures $t.Secondes)</td><td class='n'>$pc %</td><td><div class='barre $c' style='width:$w%'></div></td></tr>"
    }
    Add '</table>'

    # --- Projets x jours ---
    if ($nbJours -gt 1) {
        Add '<h2>Par jour</h2><table><tr><th>Projet</th>'
        foreach ($j in $jours) { Add "<th class='n'>$(([datetime]$j.Name).ToString('ddd dd.MM', $culture))</th>" }
        Add '<th class="n">Total</th></tr>'
        foreach ($t in $parTache) {
            $ligne = "<tr><td><span class='pastille $(Get-Couleur $t.Tache)'></span>$(Enc $t.Tache)</td>"
            foreach ($j in $jours) {
                $s = ($j.Group | Where-Object Tache -eq $t.Tache | Measure-Object Duree -Sum).Sum
                $ligne += "<td class='n'>$(if ($s) { Format-Duree $s } else { '' })</td>"
            }
            Add ($ligne + "<td class='n'><b>$(Format-Duree $t.Secondes)</b></td></tr>")
        }
        $ligne = '<tr class="total"><td>Total</td>'
        foreach ($j in $jours) { $ligne += "<td class='n'>$(Format-Duree (($j.Group | Measure-Object Duree -Sum).Sum))</td>" }
        Add ($ligne + "<td class='n'><b>$(Format-Duree $total)</b></td></tr></table>")
    }

    # --- Frises ---
    $hMin = [Math]::Max(0, [Math]::Floor(($echantillons | ForEach-Object { $_.Instant.TimeOfDay.TotalHours } | Measure-Object -Minimum).Minimum))
    $hMax = [Math]::Min(24, [Math]::Ceiling(($echantillons | ForEach-Object { $_.Instant.TimeOfDay.TotalHours } | Measure-Object -Maximum).Maximum))
    if ($hMax - $hMin -lt 4) { $hMax = [Math]::Min(24, $hMin + 4) }
    $plage = ($hMax - $hMin) * 3600
    $inv = [Globalization.CultureInfo]::InvariantCulture

    Add '<h2>Déroulé de la journée</h2><div class="legende">'
    foreach ($t in $parTache) { if ($couleur.ContainsKey($t.Tache)) { Add "<span><span class='pastille $($couleur[$t.Tache])'></span>$(Enc $t.Tache)</span>" } }
    Add "<span><span class='pastille pause'></span>Pauses</span><span><span class='pastille autre'></span>Autres projets et sans projet</span></div>"
    foreach ($j in $jours) {
        $jSecs = ($j.Group | Measure-Object Duree -Sum).Sum
        $prem = ($j.Group | Select-Object -First 1).Instant; $dern = ($j.Group | Select-Object -Last 1).Instant
        Add "<div class='jour'><div class='titre'><b>$(([datetime]$j.Name).ToString('dddd d MMMM', $culture))</b><span>$(Format-Duree $jSecs) actif · de $($prem.ToString('HH:mm')) à $($dern.ToString('HH:mm'))</span></div><div class='frise'>"
        # Fusion des échantillons consécutifs d'une même tâche
        $seg = $null
        $segments = New-Object System.Collections.Generic.List[object]
        foreach ($e in ($j.Group | Sort-Object Instant)) {
            $finS = $e.Instant.TimeOfDay.TotalSeconds
            $debS = $finS - $e.Duree
            if ($seg -and $seg.Tache -eq $e.Tache -and ($debS - $seg.Fin) -lt 60) { $seg.Fin = $finS; $seg.Secs += $e.Duree }
            else { $seg = [pscustomobject]@{ Tache = $e.Tache; Deb = $debS; Fin = $finS; Secs = $e.Duree }; $segments.Add($seg) }
        }
        foreach ($s in $segments) {
            $g = 100 * ($s.Deb - $hMin * 3600) / $plage
            $w = [Math]::Max(0.15, 100 * ($s.Fin - $s.Deb) / $plage)
            $hd = [TimeSpan]::FromSeconds($s.Deb).ToString('hh\:mm'); $hf = [TimeSpan]::FromSeconds($s.Fin).ToString('hh\:mm')
            Add "<div class='$(Get-Couleur $s.Tache)' style='left:$($g.ToString('0.###', $inv))%;width:$($w.ToString('0.###', $inv))%' title='$(Enc $s.Tache)&#10;$hd – $hf ($(Format-Duree $s.Secs))'></div>"
        }
        Add '</div><div class="graduation">'
        for ($h = $hMin; $h -le $hMax; $h += 2) { Add "<span style='left:$((100 * ($h - $hMin) * 3600 / $plage).ToString('0.###', $inv))%'>${h}h</span>" }
        Add '</div></div>'
    }

    # --- Temps sans projet identifié ---
    $sp = @($echantillons | Where-Object Tache -eq $sansProjet)
    if ($sp.Count) {
        Add '<h2>Temps sans projet identifié</h2><p class="note">Ce temps n''a pas pu être rattaché à un projet : la fenêtre ne contenait ni numéro de mandat ni mot-clé connu, et aucun projet n''était choisi dans l''icône. Pour le récupérer : choisir le projet dans l''icône pendant le travail, ou ajouter une règle dans <code>regles.csv</code> (le rapport est alors recalculé sur tout l''historique).</p>'
        Add '<table><tr><th>Catégorie</th><th class="n">Durée</th></tr>'
        $sp | Group-Object Detail | ForEach-Object { [pscustomobject]@{ D = $_.Name; S = ($_.Group | Measure-Object Duree -Sum).Sum } } |
            Sort-Object S -Descending | ForEach-Object { Add "<tr><td>$(Enc $_.D)</td><td class='n'>$(Format-Duree $_.S)</td></tr>" }
        Add '</table>'
        Add '<details><summary>Fenêtres concernées (les 40 plus longues)</summary><table><tr><th class="n">Durée</th><th>Processus</th><th>Titre de la fenêtre</th></tr>'
        $sp | Group-Object Processus, Titre | ForEach-Object {
            [pscustomobject]@{ Processus = $_.Group[0].Processus; Titre = $_.Group[0].Titre; Secondes = ($_.Group | Measure-Object Duree -Sum).Sum }
        } | Sort-Object Secondes -Descending | Select-Object -First 40 | ForEach-Object {
            Add "<tr><td class='n'>$(Format-Duree $_.Secondes)</td><td>$(Enc $_.Processus)</td><td class='titre' title='$(Enc $_.Titre)'>$(Enc $_.Titre)</td></tr>"
        }
        Add '</table></details>'
    }

    # --- Détail par projet ---
    Add '<h2>Détail par projet</h2><p class="note">Les fenêtres et discussions qui ont le plus compté dans chaque projet, pour vérifier que le classement est juste.</p>'
    foreach ($t in $parTache | Where-Object Tache -ne $sansProjet) {
        Add "<details><summary><span class='pastille $(Get-Couleur $t.Tache)'></span>$(Enc $t.Tache) — $(Format-Duree $t.Secondes)</summary><table>"
        $echantillons | Where-Object Tache -eq $t.Tache | Group-Object Titre | ForEach-Object {
            [pscustomobject]@{ Titre = $_.Name; P = $_.Group[0].Processus; S = ($_.Group | Measure-Object Duree -Sum).Sum }
        } | Sort-Object S -Descending | Select-Object -First 10 | ForEach-Object {
            Add "<tr><td class='n'>$(Format-Duree $_.S)</td><td>$(Enc $_.P)</td><td class='titre' title='$(Enc $_.Titre)'>$(Enc $_.Titre)</td></tr>"
        }
        Add '</table></details>'
    }
}
Add "<p class='pied'>Relevé automatique de la fenêtre active toutes les 10 s, projets choisis dans l'icône et discussions saisies à la main. Règles de classement : regles.csv.</p>"
Add '</div></div></body></html>'

$nom = if ($Debut -eq $Fin) { $Debut.ToString('yyyy-MM-dd') } else { $Debut.ToString('yyyy-MM-dd') + '_' + $Fin.ToString('yyyy-MM-dd') }
$html = Join-Path $dossierRapports "rapport_$nom.html"
[IO.File]::WriteAllText($html, $sb.ToString(), (New-Object System.Text.UTF8Encoding($true)))

# Récapitulatif CSV (projet x jour, en heures décimales) pour la saisie des heures
$csv = Join-Path $dossierRapports "recap_$nom.csv"
$recap = foreach ($j in $jours) {
    $j.Group | Group-Object Tache | ForEach-Object {
        [pscustomobject]@{ Jour = $j.Name; Projet = $_.Name; Heures = [Math]::Round(($_.Group | Measure-Object Duree -Sum).Sum / 3600, 2) }
    }
}
if ($recap) { $recap | Export-Csv $csv -Delimiter ';' -NoTypeInformation -Encoding UTF8 }

Write-Host "Rapport : $html"
if (-not $SansOuvrir) { Start-Process $html }
