param(
    [Parameter(Mandatory = $true)][string]$Root,
    [string]$Zip = '',
    [switch]$Main
)
# Updates Muretto in place. Settings, laps, sessions and logs are never touched.
# This script is run from a temporary copy, so it can safely replace its own folder.
. (Join-Path $PSScriptRoot 'common.ps1')

$Repo = 'marcolinifilippo/muretto'
$Keep = @('config.toml', 'logs', 'recordings', 'sessions', 'laps', '.venv', '.backup', '.git')
$Code = @('src', 'docs', 'windows', 'tests')
$work = Join-Path ([IO.Path]::GetTempPath()) ('muretto-update-' + [Guid]::NewGuid().ToString('N'))
$backup = Join-Path $Root '.backup'
$replaced = $false

function Restore-Backup {
    foreach ($name in $Code) {
        $old = Join-Path $backup $name
        if (Test-Path $old) {
            $dest = Join-Path $Root $name
            if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }
            Copy-Item $old $dest -Recurse
        }
    }
    foreach ($file in @('pyproject.toml', 'uv.lock', 'config.example.toml', 'README.md')) {
        $old = Join-Path $backup $file
        if (Test-Path $old) { Copy-Item $old (Join-Path $Root $file) -Force }
    }
}

try {
    $before = Get-Version $Root
    Write-Step 'Aggiornamento di Muretto'
    Write-Host "Versione attuale: $before"
    New-Item -ItemType Directory -Path $work | Out-Null
    $archive = Join-Path $work 'new.zip'

    if ($Zip) {
        if (-not (Test-Path $Zip)) { throw "Non trovo il file $Zip" }
        Copy-Item $Zip $archive
    } else {
        $headers = @{ 'User-Agent' = 'muretto-updater' }
        if ($Main) {
            $url = "https://github.com/$Repo/archive/refs/heads/main.zip"
        } else {
            try {
                $release = Invoke-RestMethod "https://api.github.com/repos/$Repo/releases/latest" -Headers $headers
            } catch {
                throw ('Non riesco a leggere l''ultima versione da GitHub. Controlla internet, oppure ' +
                       'chiedi a Filippo il file .zip e trascinalo sopra "Aggiorna Muretto".')
            }
            Write-Host "Ultima versione pubblicata: $($release.tag_name)"
            $url = $release.zipball_url
        }
        Write-Host 'Scarico...'
        Invoke-WebRequest $url -OutFile $archive -Headers $headers
    }

    Write-Host 'Apro l''archivio...'
    $extract = Join-Path $work 'x'
    Expand-Archive $archive -DestinationPath $extract
    $top = Get-ChildItem $extract -Directory
    if ($top.Count -ne 1 -or -not (Test-Path (Join-Path $top[0].FullName 'pyproject.toml'))) {
        throw 'L''archivio non contiene Muretto. Riprova con un altro file.'
    }
    $new = $top[0].FullName
    $after = Get-Version $new
    Write-Host "Nuova versione: $after"

    $uv = Find-Uv
    if (-not $uv) { $uv = Install-Uv }

    # Keep a copy of the current code, so a failed update can be undone.
    if (Test-Path $backup) { Remove-Item $backup -Recurse -Force }
    New-Item -ItemType Directory -Path $backup | Out-Null
    foreach ($name in $Code) {
        $src = Join-Path $Root $name
        if (Test-Path $src) { Copy-Item $src (Join-Path $backup $name) -Recurse }
    }
    foreach ($file in @('pyproject.toml', 'uv.lock', 'config.example.toml', 'README.md')) {
        $src = Join-Path $Root $file
        if (Test-Path $src) { Copy-Item $src (Join-Path $backup $file) }
    }

    # Replace the code folders whole (so files removed in the new version disappear)...
    $replaced = $true
    foreach ($name in $Code) {
        $dest = Join-Path $Root $name
        if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }
    }
    # ...then copy everything new, except what belongs to the user.
    $exclude = @('/XD') + $Keep + @('/XF', 'config.toml', 'Aggiorna Muretto.cmd')
    & robocopy $new $Root /E /NFL /NDL /NJH /NJS /NP @exclude | Out-Null
    if ($LASTEXITCODE -ge 8) { throw 'Copia dei file non riuscita.' }

    # The libraries are the ones the NEW version needs: take its list, not the one this
    # (older) script was started with.
    . (Join-Path $Root 'windows\common.ps1')

    Write-Step 'Aggiornamento delle librerie'
    Sync-Project $uv $Root

    Write-Step 'Controllo'
    Push-Location $Root
    try { Invoke-Native $uv @('run', '--no-sync', 'muretto', 'doctor') 'Il controllo finale non e'' passato.' }
    finally { Pop-Location }

    Remove-Item $backup -Recurse -Force
    Write-Host ''
    Write-Host "Aggiornato: $before -> $after. Le tue impostazioni e i tuoi giri sono intatti." -ForegroundColor Green
    exit 0
} catch {
    Write-Host ''
    Write-Host "ERRORE: $($_.Exception.Message)" -ForegroundColor Red
    if ($replaced) {
        Write-Host 'Rimetto la versione precedente...'
        try {
            Restore-Backup
            Sync-Project (Find-Uv) $Root
            Write-Host 'Fatto: Muretto e'' tornato com''era. Manda questo errore a Filippo.'
        } catch {
            Write-Host "Non e' riuscito: la copia di sicurezza e' nella cartella .backup. $($_.Exception.Message)"
        }
    }
    exit 1
} finally {
    if (Test-Path $work) { Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue }
}
