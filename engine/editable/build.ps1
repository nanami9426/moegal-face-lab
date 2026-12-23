param(
    [Parameter(Mandatory=$true)][string]$Glb,
    [string]$OutDir = $PSScriptRoot,
    [string]$Blender = 'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe'
)
$ErrorActionPreference = 'Stop'
$sourcePath = (Resolve-Path -LiteralPath $Glb).Path
$destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutDir)
foreach ($name in @('make.py','reopen.py')) {
    $scriptPath = Join-Path $PSScriptRoot $name
    & $Blender --background --factory-startup --disable-autoexec -t 6 --python-exit-code 1 -P $scriptPath -- --input $sourcePath --out $destination
    if ($LASTEXITCODE -ne 0) { throw "Blender failed on $name" }
}
Get-Item -LiteralPath (Join-Path $destination 'Editable.blend')
