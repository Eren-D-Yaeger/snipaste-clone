<#
.SYNOPSIS
    Trim a PyInstaller dist folder by removing the files named in a trim list.

.DESCRIPTION
    Reads a newline separated list of dist-relative paths, deletes exactly those
    files from -Dist, then removes directories that became empty (bottom-up).
    The -Dist root folder itself is never removed.

    Statistics are printed before and after: file counts and total bytes, plus
    how many empty directories were (or would be) removed.

    -DryRun only measures. It deletes nothing and creates nothing.

.PARAMETER Dist
    Required. The dist folder to trim. Defaults to <script dir>\dist\SnipasteClone
    (that folder is produced by build.bat; it may not exist yet).

.PARAMETER List
    Required. Path to the trim list. Defaults to
    <script dir>\tools\trim-list.txt

.PARAMETER DryRun
    Measure only. No file and no directory is touched.

.EXAMPLE
    .\trim_bundle.ps1 -Dist .\dist.probe-1732 -List .\tools\trim-list.txt -DryRun

.NOTES
    Safety: -Dist must live in a folder named dist, dist.probe-* or dist.bak-*,
    and it may never be or be inside dist.bak-20261117-1732 (the only known-good
    full bundle). Both checks throw before anything is read or removed.
    All output is ASCII on purpose (PowerShell 5.1 console encoding).
#>
[CmdletBinding()]
param(
    [string]$Dist = '',
    [string]$List = '',
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$BackupDirName = 'dist.bak-20261117-1732'

# ---------------------------------------------------------------- defaults --
$scriptRoot = $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($scriptRoot)) { $scriptRoot = (Get-Location).Path }

if ([string]::IsNullOrWhiteSpace($Dist)) { $Dist = Join-Path $scriptRoot 'dist\SnipasteClone' }
if ([string]::IsNullOrWhiteSpace($List)) { $List = Join-Path $scriptRoot 'tools\trim-list.txt' }

# ------------------------------------------------------------- safety gates --
$distFull = [System.IO.Path]::GetFullPath($Dist).TrimEnd('\', '/')
$bakFull = [System.IO.Path]::GetFullPath((Join-Path $scriptRoot $BackupDirName)).TrimEnd('\', '/')

# Gate 1: never the backup folder, never inside the backup folder.
if ($distFull.Equals($bakFull, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "REFUSED: -Dist IS the backup folder '$BackupDirName'. It is the only known-good bundle; pick a build output instead."
}
if ($distFull.StartsWith($bakFull + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "REFUSED: -Dist is INSIDE the backup folder '$BackupDirName'. That tree is read-only for this script."
}

# Gate 2: the folder must be a dist / dist.probe-* / dist.bak-* folder.
$inDistFolder = ($distFull -match '(?i)\\dist($|\\)') -or
                ($distFull -match '(?i)\\dist\.probe-') -or
                ($distFull -match '(?i)\\dist\.bak-')
if (-not $inDistFolder) {
    throw "REFUSED: -Dist must sit in a 'dist', 'dist.probe-*' or 'dist.bak-*' folder. Got: $distFull"
}

if (-not (Test-Path -LiteralPath $distFull -PathType Container)) {
    throw "-Dist folder not found: $distFull"
}
if (-not (Test-Path -LiteralPath $List -PathType Leaf)) {
    throw "-List file not found: $List"
}

# ------------------------------------------------------------- read targets --
$raw = Get-Content -LiteralPath $List
$targets = New-Object System.Collections.Generic.List[string]
$seen = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)

foreach ($line in $raw) {
    if ($null -eq $line) { continue }
    $p = $line.Trim()
    if ($p.Length -eq 0) { continue }
    if ($p.StartsWith('#')) { continue }
    $p = $p.Replace('/', '\')
    while ($p.StartsWith('.\')) { $p = $p.Substring(2) }
    if ($p.StartsWith('\')) { throw "REFUSED: absolute path in list: '$p'" }
    if ($p -match '(^|\\)\.\.(\\|$)') { throw "REFUSED: parent traversal in list: '$p'" }
    if ($p -match '^[A-Za-z]:') { throw "REFUSED: drive rooted path in list: '$p'" }
    if ($seen.Add($p)) { $targets.Add($p) }
}

# --------------------------------------------------------------- before state
$beforeFiles = @(Get-ChildItem -LiteralPath $distFull -Recurse -File -Force)
$beforeCount = $beforeFiles.Count
$beforeBytes = [long]0
foreach ($f in $beforeFiles) { $beforeBytes += $f.Length }

$delBytes = [long]0
$present = New-Object System.Collections.Generic.List[string]
foreach ($t in $targets) {
    $full = Join-Path $distFull $t
    if (Test-Path -LiteralPath $full -PathType Leaf) {
        $present.Add($t)
        $delBytes += (Get-Item -LiteralPath $full -Force).Length
    }
}
$missingCount = $targets.Count - $present.Count

$deletedSet = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
foreach ($t in $present) { [void]$deletedSet.Add($t) }

# ---- simulation: which directories would become empty (used by -DryRun only) --
$remainingByDir = @{}
foreach ($f in $beforeFiles) {
    $rel = $f.FullName.Substring($distFull.Length).TrimStart('\')
    if (-not $deletedSet.Contains($rel)) {
        $d = [System.IO.Path]::GetDirectoryName($f.FullName)
        if ($remainingByDir.ContainsKey($d)) { $remainingByDir[$d] = [int]$remainingByDir[$d] + 1 }
        else { $remainingByDir[$d] = 1 }
    }
}

$allDirs = @(Get-ChildItem -LiteralPath $distFull -Recurse -Directory -Force)
$childrenOf = @{}
foreach ($d in $allDirs) {
    $par = $d.Parent
    if ($null -ne $par) {
        if (-not $childrenOf.ContainsKey($par.FullName)) {
            $childrenOf[$par.FullName] = New-Object System.Collections.Generic.List[string]
        }
        [void]$childrenOf[$par.FullName].Add($d.FullName)
    }
}

$wouldRemoveDirs = 0
if ($DryRun) {
    $retained = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
    $deepFirst = @($allDirs | Sort-Object { $_.FullName.Length } -Descending)
    foreach ($d in $deepFirst) {
        $hasFiles = ($remainingByDir.ContainsKey($d.FullName)) -and ([int]$remainingByDir[$d.FullName] -gt 0)
        $hasKeptChild = $false
        if ($childrenOf.ContainsKey($d.FullName)) {
            foreach ($c in $childrenOf[$d.FullName]) {
                if ($retained.Contains($c)) { $hasKeptChild = $true; break }
            }
        }
        if ($hasFiles -or $hasKeptChild) { [void]$retained.Add($d.FullName) }
        else { $wouldRemoveDirs++ }
    }
}

# ------------------------------------------------------------------ header ---
$mode = if ($DryRun) { 'DRY-RUN (measure only, nothing is deleted)' } else { 'LIVE (files will be deleted)' }
Write-Host '=== trim_bundle.ps1 ==='
Write-Host ("Mode           : {0}" -f $mode)
Write-Host ("Dist           : {0}" -f $distFull)
Write-Host ("List           : {0}" -f ([System.IO.Path]::GetFullPath($List)))
Write-Host ("List entries   : {0}" -f $targets.Count)
Write-Host ("Found in dist  : {0}" -f $present.Count)
Write-Host ("Not found      : {0}" -f $missingCount)
Write-Host ("To delete      : {0} files, {1:N1} MB" -f $present.Count, ($delBytes / 1MB))
Write-Host ("Before         : {0} files, {1:N1} MB" -f $beforeCount, ($beforeBytes / 1MB))

if ($DryRun) {
    Write-Host ("Empty dirs     : {0} would be removed" -f $wouldRemoveDirs)
    Write-Host ("After (est.)   : {0} files, {1:N1} MB" -f ($beforeCount - $present.Count), (($beforeBytes - $delBytes) / 1MB))
    Write-Host 'No changes were made.'
    return
}

# --------------------------------------------------------------- live delete --
$delFiles = 0
foreach ($t in $present) {
    $full = Join-Path $distFull $t
    Remove-Item -LiteralPath $full -Force
    $delFiles++
}

# Cleanup empty directories, deepest first; never the -Dist root itself.
$removedDirs = 0
$dirsDeepFirst = @(Get-ChildItem -LiteralPath $distFull -Recurse -Directory -Force |
                   Sort-Object { $_.FullName.Length } -Descending)
foreach ($d in $dirsDeepFirst) {
    if ([System.IO.Directory]::GetFileSystemEntries($d.FullName).Length -eq 0) {
        Remove-Item -LiteralPath $d.FullName -Force
        $removedDirs++
    }
}

# -------------------------------------------------------------- after state --
$afterFiles = @(Get-ChildItem -LiteralPath $distFull -Recurse -File -Force)
$afterBytes = [long]0
foreach ($f in $afterFiles) { $afterBytes += $f.Length }

Write-Host '--- done ---'
Write-Host ("Deleted files  : {0}" -f $delFiles)
Write-Host ("Deleted dirs   : {0}" -f $removedDirs)
Write-Host ("After          : {0} files, {1:N1} MB" -f $afterFiles.Count, ($afterBytes / 1MB))
Write-Host ("Saved          : {0} files, {1:N1} MB" -f ($beforeCount - $afterFiles.Count), (($beforeBytes - $afterBytes) / 1MB))
