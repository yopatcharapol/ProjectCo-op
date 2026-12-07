param(
    [string[]]$Inputs = @(
        "thesis/chapters/chapter_1.md",
        "thesis/chapters/chapter_2.md"
    ),
    [string]$OutputBase = "thesis/output/thesis_draft",
    [switch]$Final,
    [switch]$SkipPdf
)

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$builder = Join-Path $PSScriptRoot 'build_thesis.py'
$vbsExporter = Join-Path $PSScriptRoot 'export_word_pdf.vbs'

$resolvedInputs = @()
foreach ($inPath in $Inputs) {
    $full = if ([System.IO.Path]::IsPathRooted($inPath)) { $inPath } else { Join-Path $repoRoot $inPath }
    if (-not (Test-Path -LiteralPath $full -PathType Leaf)) { throw "Input Markdown not found: $full" }
    $resolvedInputs += (Resolve-Path -LiteralPath $full).Path
}

$outBaseFull = if ([System.IO.Path]::IsPathRooted($OutputBase)) { $OutputBase } else { Join-Path $repoRoot $OutputBase }
$outDir = Split-Path -Parent $outBaseFull
$null = New-Item -ItemType Directory -Path $outDir -Force

$docxPath = "$outBaseFull.docx"
$pdfPath = "$outBaseFull.pdf"

# Step 1: Build .docx and run automated XML spec audit
$pyArgs = @($builder) + $resolvedInputs + @('-o', $docxPath)
if ($Final) { $pyArgs += '--final' }

Write-Host "=== Step 1: Building .docx & running Spec Audit ===" -ForegroundColor Cyan
& python @pyArgs
if ($LASTEXITCODE -ne 0) { throw "build_thesis.py failed with exit code $LASTEXITCODE" }

if ($SkipPdf) {
    Write-Host "Skipped Word PDF export (-SkipPdf)."
    return
}

# Step 2: Use REAL local Microsoft Word (via late-bound VBScript COM to avoid Office PIA TypeLib issues)
Write-Host "=== Step 2: Exporting exact Word layout to PDF via Microsoft Word ===" -ForegroundColor Cyan
& cscript //nologo $vbsExporter $docxPath $pdfPath
if ($LASTEXITCODE -ne 0) { throw "export_word_pdf.vbs failed with exit code $LASTEXITCODE" }

Get-Item -LiteralPath $docxPath, $pdfPath | Select-Object Name, Length, LastWriteTime | Format-Table -AutoSize
