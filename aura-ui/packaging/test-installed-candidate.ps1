param(
    [Parameter(Mandatory = $true)][string]$StagingRoot,
    [Parameter(Mandatory = $true)][string]$TestRoot
)
$ErrorActionPreference = 'Stop'
if (-not [IO.Path]::IsPathFullyQualified($TestRoot) -or (Test-Path -LiteralPath $TestRoot)) {
    throw 'Test root must be a new absolute directory.'
}
New-Item -ItemType Directory -Path $TestRoot | Out-Null
$InstallRoot = Join-Path $TestRoot 'install'
$outside = Join-Path $TestRoot 'outside-install.txt'
Set-Content -LiteralPath $outside -Value 'preserve'
$installer = Join-Path $StagingRoot 'output/AURA-Windows-Test-Candidate-Setup.exe'
$expectedManifest = Join-Path $StagingRoot 'app/candidate-files.json'
$installedManifest = Join-Path $InstallRoot 'resources/app/candidate-files.json'
$exe = Join-Path $InstallRoot 'AURA-Windows-Test-Candidate.exe'

function Assert-Process([string]$File, [string]$Arguments, [int]$Expected) {
    $outcome = Start-Process -FilePath $File -ArgumentList $Arguments -PassThru -Wait
    if ($outcome.ExitCode -ne $Expected) {
        throw "$([IO.Path]::GetFileName($File)): expected $Expected, got $($outcome.ExitCode)."
    }
}

function Install-Candidate {
    Assert-Process $installer "/S /currentuser /D=$InstallRoot" 0
    if ((Get-FileHash -LiteralPath $expectedManifest).Hash -ne (Get-FileHash -LiteralPath $installedManifest).Hash) {
        throw 'Installed file inventory differs from the independent build inventory.'
    }
    $inventory = Get-Content -LiteralPath $expectedManifest -Raw | ConvertFrom-Json
    foreach ($entry in $inventory.files) {
        if ((Get-FileHash -LiteralPath (Join-Path "$InstallRoot/resources/app" $entry.name)).Hash -ne $entry.sha256) {
            throw "File differs from the independent build inventory: $($entry.name)"
        }
    }
    Assert-Process $exe '--verify-only' 0
}

function Uninstall-Candidate {
    $uninstaller = @(Get-ChildItem -LiteralPath $InstallRoot -Filter 'Uninstall*.exe' -File)
    if ($uninstaller.Count -ne 1) { throw 'Expected one NSIS uninstaller in the test install.' }
    Assert-Process $uninstaller[0].FullName '/S /currentuser' 0
    if (Test-Path -LiteralPath $exe) { throw 'Candidate executable was not removed.' }
    if ((Get-Content -LiteralPath $outside -Raw).Trim() -ne 'preserve') { throw 'Outside sentinel changed.' }
}

Install-Candidate
$index = Join-Path $InstallRoot 'resources/app/dist/index.html'
Add-Content -LiteralPath $index -Value 'tampered witness'
Assert-Process $exe '--verify-only' 37
Remove-Item -LiteralPath $index
Assert-Process $exe '--verify-only' 37
Uninstall-Candidate
Install-Candidate
Uninstall-Candidate
Get-FileHash -LiteralPath $installer
