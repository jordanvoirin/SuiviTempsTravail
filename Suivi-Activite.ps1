# Suivi-Activite.ps1
# Enregistre toutes les N secondes la fenêtre au premier plan (processus + titre)
# et le temps écoulé depuis la dernière action clavier/souris.
# Une ligne par échantillon dans donnees\AAAA-MM-JJ.csv (séparateur ;, UTF-8).
# Rien ne quitte le poste.

param(
    [int]$Intervalle = 10   # secondes entre deux échantillons
)

$ErrorActionPreference = 'Continue'
$dossier = Join-Path $PSScriptRoot 'donnees'
New-Item -ItemType Directory -Force $dossier | Out-Null

# Une seule instance à la fois
$mutex = New-Object System.Threading.Mutex($false, 'Local\SuiviTemps-Activite')
# (un verrou "abandonné" par une instance arrêtée de force nous revient : on continue)
$libre = try { $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $true }
if (-not $libre) { exit }

Add-Type @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class SuiviWin32 {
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

function Format-Champ([string]$s) {
    if ($null -eq $s) { return '""' }
    $s = $s -replace '[\r\n]+', ' '
    return '"' + $s.Replace('"', '""') + '"'
}

$utf8 = New-Object System.Text.UTF8Encoding($true)
$precedent = Get-Date

while ($true) {
    Start-Sleep -Seconds $Intervalle
    try {
        $maintenant = Get-Date
        $ecoule = [int][Math]::Round(($maintenant - $precedent).TotalSeconds)
        $precedent = $maintenant
        # Après une mise en veille, l'écart est grand : on ne compte qu'un intervalle
        if ($ecoule -gt 3 * $Intervalle -or $ecoule -le 0) { $ecoule = $Intervalle }

        $hwnd = [SuiviWin32]::GetForegroundWindow()
        $processus = ''
        $titre = ''
        if ($hwnd -ne [IntPtr]::Zero) {
            $procId = [uint32]0
            [void][SuiviWin32]::GetWindowThreadProcessId($hwnd, [ref]$procId)
            $titre = [SuiviWin32]::Title($hwnd)
            try { $processus = (Get-Process -Id $procId -ErrorAction Stop).ProcessName } catch { $processus = '?' }
        }
        $inactif = [SuiviWin32]::IdleSeconds()
        $verrouille = if ($hwnd -eq [IntPtr]::Zero -or $processus -eq 'LockApp' -or $processus -eq 'LogonUI') { 1 } else { 0 }

        $fichier = Join-Path $dossier ($maintenant.ToString('yyyy-MM-dd') + '.csv')
        if (-not (Test-Path $fichier)) {
            [IO.File]::AppendAllText($fichier, "Horodatage;Duree_s;Processus;Titre;Inactif_s;Verrouille`r`n", $utf8)
        }
        $ligne = @(
            $maintenant.ToString('yyyy-MM-ddTHH:mm:ss'),
            $ecoule,
            (Format-Champ $processus),
            (Format-Champ $titre),
            $inactif,
            $verrouille
        ) -join ';'
        [IO.File]::AppendAllText($fichier, $ligne + "`r`n", $utf8)
    } catch {
        # On ne s'arrête jamais pour une erreur ponctuelle (fichier ouvert dans Excel, etc.)
    }
}
