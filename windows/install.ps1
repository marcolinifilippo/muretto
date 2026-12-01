param([Parameter(Mandatory = $true)][string]$Root)
# Installs Muretto in the folder it was unzipped to. Plain ASCII on purpose.
. (Join-Path $PSScriptRoot 'common.ps1')

try {
    Write-Step '1/4 Controllo di uv'
    $uv = Find-Uv
    if (-not $uv) { $uv = Install-Uv } else { Write-Host 'uv e'' gia'' installato.' }

    Write-Step '2/4 Installazione di Python e delle librerie (alcuni minuti)'
    Sync-Project $uv $Root

    Write-Step '3/4 Voce italiana di Windows'
    if (Test-ItalianVoice) {
        Write-Host 'Voce italiana trovata.'
    } else {
        Write-Host 'ATTENZIONE: Windows non ha una voce italiana installata.' -ForegroundColor Yellow
        Write-Host 'Aggiungila da Impostazioni > Ora e lingua > Lingua e area geografica >'
        Write-Host 'Aggiungi una lingua > Italiano, con la casella "Sintesi vocale" selezionata.'
        Write-Host 'La guida spiega tutti i passi. Poi riavvia il computer.'
    }

    Write-Step '4/4 Collegamento sul desktop'
    $desktop = [Environment]::GetFolderPath('Desktop')
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut((Join-Path $desktop 'Muretto.lnk'))
    $link.TargetPath = Join-Path $Root 'Avvia Muretto.cmd'
    $link.WorkingDirectory = $Root
    $link.Description = 'Ingegnere di pista per F1 25'
    $link.Save()
    Write-Host 'Creato il collegamento "Muretto" sul desktop.'

    if (-not (Test-Path (Join-Path $Root 'config.toml'))) {
        Write-Step 'Configurazione guidata'
        Push-Location $Root
        try { & $uv run --no-sync muretto setup } finally { Pop-Location }
    }

    Write-Host ''
    Write-Host 'Installazione finita. Per usare Muretto apri il collegamento sul desktop.' -ForegroundColor Green
    exit 0
} catch {
    Write-Host ''
    Write-Host "ERRORE: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host 'Fai una foto o copia questo testo e mandalo a Filippo.'
    exit 1
}
