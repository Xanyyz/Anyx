# Convertit des documents en PDF avec Microsoft Word, sans fenêtre. Lancé par anyx/moteur/word.py.
#
# Un seul Word sert toute une série de documents : le lancer coûte plusieurs secondes.
# Les demandes arrivent une par ligne, en JSON : {"source": "...", "cible": "...", "ecran": false}
# ou {"echauffement": true, "cible": "..."} : un PDF vide, pour que Word charge tout à l'avance.
# Les chemins restent des données, jamais du code. Réponses, une ligne chacune :
#   pret <numéro du Word lancé, ou 0>   une fois Word ouvert
#   ok                                  le PDF est écrit
#   erreur <raison>                     ce document-là n'a pas pu être converti
# Le script s'arrête, et ferme son Word, quand Anyx ferme l'entrée.
$ErrorActionPreference = 'Stop'

function Repondre([string]$texte) {
    [Console]::Out.WriteLine($texte)
    [Console]::Out.Flush()
}

function Raison($erreur) {
    return ($erreur.Exception.Message -replace '\s+', ' ').Trim()
}

try {
    $avant = @(Get-Process WINWORD -ErrorAction SilentlyContinue | ForEach-Object Id)
    # Windows lance toujours un Word à part pour un programme : jamais celui où l'on travaille.
    $word = New-Object -ComObject Word.Application
} catch {
    Repondre ("erreur " + (Raison $_))
    exit 1
}
$nouveaux = @(Get-Process WINWORD -ErrorAction SilentlyContinue |
    Where-Object { $avant -notcontains $_.Id })
# Ne fermer Word que s'il est bien le nôtre : apparu à l'instant, et sans document ouvert.
$a_nous = $nouveaux.Count -eq 1 -and $word.Documents.Count -eq 0
try {
    $word.Visible = $false
    $word.DisplayAlerts = 0          # wdAlertsNone : aucune question
    $word.AutomationSecurity = 3     # msoAutomationSecurityForceDisable : aucune macro
    $word.Options.UpdateLinksAtOpen = $false
    if ($a_nous) { Repondre ("pret " + $nouveaux[0].Id) } else { Repondre "pret 0" }

    $sans = [Type]::Missing
    # Un faux mot de passe : un document protégé échoue tout de suite au lieu d'en demander un.
    $faux = 'anyx-sans-mot-de-passe'
    while ($null -ne ($ligne = [Console]::In.ReadLine())) {
        $document = $null
        try {
            $demande = $ligne | ConvertFrom-Json
            if ($demande.echauffement) {
                $document = $word.Documents.Add()
            } else {
                $document = $word.Documents.OpenNoRepairDialog([string]$demande.source, $false,
                    $true, $false, $faux, $faux, $false, $faux, $faux, $sans, $sans, $false)
            }
            $optimiser = 0                                  # pour l'impression
            if ($demande.ecran) { $optimiser = 1 }          # plus léger, pour l'écran
            # 17 : PDF. Sans les propriétés du document (nom de l'auteur...).
            # Les titres deviennent des signets, et le PDF reste lisible à voix haute.
            $document.ExportAsFixedFormat([string]$demande.cible, 17, $false, $optimiser, 0, 1, 1, 0,
                $false, $true, 1, $true, $true, $false)
            Repondre "ok"
        } catch {
            Repondre ("erreur " + (Raison $_))
        } finally {
            if ($document) {
                try { $document.Close([ref]0) } catch { }
                [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($document)
            }
        }
    }
} finally {
    if ($a_nous) { try { $word.Quit([ref]0) } catch { } }
    [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($word)
}
