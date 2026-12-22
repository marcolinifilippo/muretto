# Shared helpers for the Muretto install and update scripts.
# Keep this file plain ASCII: Windows PowerShell 5.1 reads it with the ANSI code page.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Extras = @('--extra', 'radio', '--extra', 'conversation', '--extra', 'dashboard', '--extra', 'panel')

function Write-Step([string]$Text) {
    Write-Host ''
    Write-Host "=== $Text ===" -ForegroundColor Cyan
}

function Find-Uv {
    $cmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidate = Join-Path $env:USERPROFILE '.local\bin\uv.exe'
    if (Test-Path $candidate) { return $candidate }
    return $null
}

function Install-Uv {
    Write-Host 'Installo uv (il programma che prepara Python). Non servono i diritti di amministratore.'
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    $uv = Find-Uv
    if (-not $uv) { throw 'uv non risulta installato. Controlla la connessione a internet e riprova.' }
    return $uv
}

function Invoke-Native([string]$Exe, [string[]]$Arguments, [string]$Failure) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw $Failure }
}

function Sync-Project([string]$Uv, [string]$Root) {
    Push-Location $Root
    try {
        Invoke-Native $Uv (@('sync', '--locked') + $Extras) 'Installazione delle librerie non riuscita.'
    } finally {
        Pop-Location
    }
}

# Muretto speaks with both kinds of Windows voices: SAPI and OneCore.
function Test-ItalianVoice {
    try {
        Add-Type -AssemblyName System.Speech
        $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
        $found = $synth.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'it*' }
        $synth.Dispose()
        if ($found) { return $true }
    } catch { }
    try {
        Add-Type -AssemblyName System.Runtime.WindowsRuntime
        # A type name in brackets must stay on one line.
        $null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
        $found = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices |
            Where-Object { $_.Language -like 'it*' }
        return [bool]$found
    } catch {
        return $false
    }
}

function Get-Version([string]$Root) {
    $file = Join-Path $Root 'pyproject.toml'
    if (-not (Test-Path $file)) { return '?' }
    $line = Select-String -Path $file -Pattern '^version\s*=\s*"([^"]+)"' | Select-Object -First 1
    if ($line) { return $line.Matches[0].Groups[1].Value }
    return '?'
}
