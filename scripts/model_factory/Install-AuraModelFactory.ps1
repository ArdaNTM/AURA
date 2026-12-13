#requires -Version 5.1
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [Parameter(Mandatory = $true)]
    [string] $UbuntuRootfs,
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[0-9a-fA-F]{64}$')]
    [string] $RootfsSha256,
    [switch] $Apply
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT -or -not [Environment]::Is64BitProcess) {
    throw 'Bu giriş noktasını 64 bit Windows PowerShell üzerinde çalıştır.'
}
# Do not install/enable WSL itself; this command creates only a new distro.
$Root = 'D:\aura-model-factory'
$Distro = 'AURA-Model-Factory'
$InstallDir = Join-Path $Root 'wsl'
$InputDir = Join-Path $Root 'input'
$OutputDir = Join-Path $Root 'output'
$MinFree = 100GB
$Registry = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss'

function Assert-PlainPath([string] $Path, [bool] $Directory, [bool] $AllowMissing = $false) {
    $relative = $Path.Substring(3)
    $prefix = 'D:\'
    foreach ($segment in $relative.Split('\')) {
        $prefix = Join-Path $prefix $segment
        $node = Get-Item -LiteralPath $prefix -Force -ErrorAction SilentlyContinue
        if ($null -eq $node) {
            if ($AllowMissing) { return }
            throw 'Gerekli D: yolu bulunamadı.'
        }
        if (($node.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw 'D: yolunda bağlantı, junction veya bağlama noktası var.'
        }
        if ($prefix -eq $Path -and -not $Directory) {
            if ($node.PSIsContainer) { throw 'Dosya beklenen yerde klasör var.' }
        } elseif (-not $node.PSIsContainer) {
            throw 'Klasör beklenen yerde dosya var.'
        }
    }
}

function Assert-DPathSyntax([string] $Value) {
    if ($Value -notmatch '^[dD]:\\[^/]+$') { throw 'Tam ve yerel bir D: yolu gerekli.' }
    foreach ($segment in $Value.Substring(3).Split('\')) {
        if (-not $segment -or $segment.EndsWith('.') -or $segment.EndsWith(' ') -or
            $segment -match '[<>:"|?*\x00-\x1F]' -or
            $segment -match '^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(\.|$)') {
            throw 'D: yolunda güvenli olmayan bir ad var.'
        }
    }
    return [IO.Path]::GetFullPath($Value)
}

function Get-WslRegistrations {
    if (-not (Test-Path -LiteralPath $Registry)) { return }
    Get-ChildItem -LiteralPath $Registry | ForEach-Object {
        $reg = Get-ItemProperty -LiteralPath $_.PSPath
        if ($null -ne $reg.PSObject.Properties['DistributionName']) { $reg }
    }
}

function Get-WslNames([bool] $Running) {
    $argsList = @('--list', '--quiet')
    if ($Running) { $argsList += '--running' }
    $lines = @(& $script:Wsl @argsList)
    if ($LASTEXITCODE -ne 0) {
        throw 'WSL dağıtım listesi doğrulanamadı. Mevcut Windows/WSL kurulumuna dokunulmadı.'
    }
    foreach ($line in $lines) {
        $name = ([string] $line).Replace([string][char]0, '').Trim([char]0xFEFF).Trim()
        if ($name) { $name }
    }
}

function Assert-WslSwap {
    $config = Join-Path ([Environment]::GetFolderPath('UserProfile')) '.wslconfig'
    $file = Get-Item -LiteralPath $config -Force -ErrorAction SilentlyContinue
    if ($null -eq $file -or $file.PSIsContainer -or $file.Length -gt 65536 -or
        ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw '.wslconfig güvenli biçimde okunamadı. Varsayılan WSL swap C: üzerinde olabilir; içe aktarma durdu.'
    }
    $section = ''
    $seen = $false
    $swap = $null
    $swapFile = $null
    foreach ($raw in [IO.File]::ReadAllLines($config)) {
        $line = $raw.Trim()
        if (-not $line -or $line.StartsWith('#') -or $line.StartsWith(';')) { continue }
        if ($line -match '^\[([^\]]+)\]$') {
            $section = $Matches[1]
            if ($section -eq 'wsl2') {
                if ($seen) { throw '.wslconfig içinde tekrar eden [wsl2] bölümü var.' }
                $seen = $true
            }
            continue
        }
        if ($line.StartsWith('[')) { throw '.wslconfig bölüm başlığı okunamadı.' }
        if ($section -ne 'wsl2') { continue }
        if ($line -notmatch '^([^=]+)=(.*)$') { throw '.wslconfig [wsl2] ayarı okunamadı.' }
        $key = $Matches[1].Trim()
        $value = $Matches[2].Trim()
        if ($key -eq 'swap') {
            if ($null -ne $swap) { throw '.wslconfig swap ayarı birden çok kez yazılmış.' }
            $swap = $value
        } elseif ($key -eq 'swapFile') {
            if ($null -ne $swapFile) { throw '.wslconfig swapFile ayarı birden çok kez yazılmış.' }
            $swapFile = $value
        }
    }
    if ($swap -eq '0') { return }
    if ($swapFile) {
        # Microsoft documents double escaped backslashes in Windows paths.
        if ($swapFile -notmatch '^[dD]:\\\\') { throw 'WSL swapFile D: üzerinde doğrulanamadı.' }
        $safeSwapFile = Assert-DPathSyntax ($swapFile.Replace('\\', '\'))
        if ($safeSwapFile.StartsWith($Root + '\', [StringComparison]::OrdinalIgnoreCase) -and
            -not $safeSwapFile.StartsWith($InstallDir + '\', [StringComparison]::OrdinalIgnoreCase)) {
            Assert-PlainPath $safeSwapFile $false
            return
        }
    }
    throw '.wslconfig içinde swap=0 veya AURA D: klasöründe mevcut, normal bir swap dosyası gerekiyor. Betik bu küresel ayarı değiştirmez.'
}

# Require a normal fixed disk partition; excludes network and SUBST aliases.
$disk = Get-CimInstance -ClassName Win32_LogicalDisk -Filter "DeviceID='D:'"
$partition = @(Get-Partition -DriveLetter D)
if ($null -eq $disk -or $disk.DriveType -ne 3 -or $disk.FileSystem -ne 'NTFS' -or
    $partition.Count -ne 1 -or $disk.FreeSpace -lt $MinFree) {
    throw 'D: normal bir NTFS bölümü olmalı ve en az 100 GiB boş alan bulunmalı.'
}
$script:Wsl = Join-Path ([Environment]::SystemDirectory) 'wsl.exe'
if (-not [IO.File]::Exists($script:Wsl)) { throw 'WSL hazır değil; betik Windows bileşeni yüklemez.' }
$rootfs = Assert-DPathSyntax $UbuntuRootfs
if ($rootfs -notmatch '\.tar(\.gz)?$' -or
    $rootfs.StartsWith($InstallDir + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Kurulum konumunun dışında, D: üzerindeki güvenilen Ubuntu .tar veya .tar.gz girdisini kullan.'
}
Assert-PlainPath $rootfs $false
Assert-PlainPath $Root $true $true
Assert-PlainPath $InputDir $true $true
Assert-PlainPath $OutputDir $true $true
if ($null -ne (Get-Item -LiteralPath $InstallDir -Force -ErrorAction SilentlyContinue)) {
    throw 'WSL hedefi zaten var; hiçbir dosyanın üzerine yazılmayacak.'
}

# The registered name or install path may already belong to an existing distro.
$registrations = @(Get-WslRegistrations)
foreach ($registration in $registrations) {
    if ($registration.DistributionName -eq $Distro -or
        ($null -ne $registration.PSObject.Properties['BasePath'] -and
         ([string] $registration.BasePath).TrimEnd('\').Replace('\\?\', '') -eq $InstallDir)) {
        throw 'AURA dağıtımı veya hedef yol zaten kayıtlı; mevcut dağıtım değiştirilmedi.'
    }
}
& $script:Wsl '--status' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'WSL hazır değil; betik Windows bileşeni yüklemez.' }
if ($registrations.Count -gt 0 -and $Distro -in @(Get-WslNames $false)) {
    throw 'AURA dağıtımı zaten kayıtlı; işlem durdu.'
}
Assert-WslSwap
if (@(Get-Process -Name 'VmmemWSL' -ErrorAction SilentlyContinue).Count -ne 0 -or
    ($registrations.Count -gt 0 -and @(Get-WslNames $true).Count -ne 0)) {
    throw 'Çalışan bir WSL dağıtımı var. Mevcut WSL/Docker oturumları değiştirilmedi; boş bir bakım aralığında yeniden dene.'
}

# Keep the original open for read sharing through import; disallow writes/deletes
# while hashing and while WSL opens the same pinned tar for reading.
$stream = [IO.File]::Open($rootfs, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
try {
    $hash = [Security.Cryptography.SHA256]::Create()
    try { $actual = ([BitConverter]::ToString($hash.ComputeHash($stream))).Replace('-', '') }
    finally { $hash.Dispose() }
    if ($actual -ne $RootfsSha256) { throw 'Ubuntu arşivinin SHA-256 değeri eşleşmedi.' }
    if (-not $Apply -or -not $PSCmdlet.ShouldProcess($InstallDir, 'Yeni AURA WSL2 dağıtımını içe aktar')) {
        Write-Output 'Hazır: ön koşullar ve Ubuntu SHA-256 doğrulandı. D: sürücüsüne veya WSL kaydına yazılmadı. Açık uygulama için -Apply kullan.'
        return
    }

    if (@(Get-WslRegistrations | Where-Object { $_.DistributionName -eq $Distro }).Count -ne 0) {
        throw 'AURA dağıtımı ön kontrolden sonra oluşturuldu; işlem durdu.'
    }
    Assert-WslSwap
    Assert-PlainPath $rootfs $false
    Assert-PlainPath $Root $true $true
    if (-not (Test-Path -LiteralPath $Root)) { New-Item -ItemType Directory -Path $Root | Out-Null }
    foreach ($dir in @($InputDir, $OutputDir)) {
        Assert-PlainPath $dir $true $true
        if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    }
    New-Item -ItemType Directory -Path $InstallDir | Out-Null
    Assert-PlainPath $InstallDir $true
    & $script:Wsl '--import' $Distro $InstallDir $rootfs '--version' '2'
    if ($LASTEXITCODE -ne 0) {
        throw 'WSL içe aktarma tamamlanmadı. Oluşan dosyalar inceleme için bırakıldı; otomatik silme yapılmadı.'
    }
    $registered = @(Get-WslRegistrations | Where-Object { $_.DistributionName -eq $Distro })
    if ($registered.Count -ne 1 -or $registered[0].Version -ne 2 -or
        ([string] $registered[0].BasePath).TrimEnd('\').Replace('\\?\', '') -ne $InstallDir) {
        throw 'İçe aktarma sonrası WSL2 kaydı doğrulanamadı. Otomatik silme veya geri alma yapılmadı.'
    }
    $vhdName = 'ext4.vhdx'
    $vhdProperty = $registered[0].PSObject.Properties['VhdFileName']
    if ($null -ne $vhdProperty) { $vhdName = [string] $vhdProperty.Value }
    if ($vhdName -notmatch '^[A-Za-z0-9_.-]+\.vhdx$') { throw 'VHDX adı doğrulanamadı.' }
    Assert-PlainPath (Join-Path $InstallDir $vhdName) $false
    Write-Output 'Yeni AURA-Model-Factory WSL2 dağıtımı ve VHDX D: üzerinde doğrulandı. Dağıtımda komut çalıştırılmadı; Python/CUDA eğitime hazır kabul edilmedi.'
} finally {
    $stream.Dispose()
}
