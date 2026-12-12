param([Parameter(Mandatory=$true)][string]$Assembly, [Parameter(Mandatory=$true)][string]$TestAssembly, [Parameter(Mandatory=$true)][string]$Helper, [Parameter(Mandatory=$true)][string]$Root)
$ErrorActionPreference = 'Stop'
if (!$Root -or ![IO.Path]::IsPathRooted($Root) -or (Test-Path -LiteralPath $Root)) { throw 'A new owned control root is required' }
New-Item -ItemType Directory $Root | Out-Null
$production = [Reflection.Assembly]::Load([IO.File]::ReadAllBytes($Assembly)).GetType('CleanupBootstrap', $true)
$test = [Reflection.Assembly]::Load([IO.File]::ReadAllBytes($TestAssembly)).GetType('CleanupBootstrap', $true)
if ($production.GetMethod('RunForTest')) { throw 'Production bootstrap exposes the test hook' }
function InvokeBootstrap([type]$type, [string]$method, [string]$stage, [byte[]]$helper, [string]$digest, [byte[]]$request, [Action]$gap) {
  $invokeArgs = [object[]]::new($(if ($method -eq 'RunForTest') { 5 } else { 4 }))
  $invokeArgs[0] = $stage; $invokeArgs[1] = $helper; $invokeArgs[2] = $digest; $invokeArgs[3] = $request
  if ($invokeArgs.Length -eq 5) { $invokeArgs[4] = $gap }
  return $type.GetMethod($method).Invoke($null, $invokeArgs)
}
$helperBytes = [IO.File]::ReadAllBytes($Helper)
$hash = (Get-FileHash -Algorithm SHA256 $Helper).Hash
function Request([string]$target) {
  $bytes = [Text.Encoding]::Unicode.GetBytes($target)
  $memory = [IO.MemoryStream]::new()
  $writer = [IO.BinaryWriter]::new($memory)
  try {
    $writer.Write([Text.Encoding]::ASCII.GetBytes('BNCLEAN1'))
    $writer.Write([byte]1)
    $writer.Write([uint32]($bytes.Length / 2))
    $writer.Write($bytes)
    $writer.Flush()
    return ,$memory.ToArray()
  } finally { $writer.Dispose(); $memory.Dispose() }
}
$checks = [ordered]@{}
# Normal execution removes the target and the exact temporary helper.
$normal = Join-Path $Root 'normal'; New-Item -ItemType Directory $normal | Out-Null
[IO.File]::WriteAllText((Join-Path $normal 'owned.txt'), 'owned')
$normalStage = Join-Path $Root 'normal-helper.exe'
$exit = InvokeBootstrap $production Run $normalStage $helperBytes $hash (Request $normal) $null
$checks.normal = $exit -eq 0 -and !(Test-Path -LiteralPath $normal) -and !(Test-Path -LiteralPath $normalStage)
# Replace the just-created staging path with a different file containing the
# exact same bytes. The file ID check must reject it without deleting it.
$regularVictim = Join-Path $Root 'regular-victim'; New-Item -ItemType Directory $regularVictim | Out-Null
[IO.File]::WriteAllText((Join-Path $regularVictim 'keep'), 'keep')
$regularStage = Join-Path $Root 'regular-helper.exe'; $regularOriginal = Join-Path $Root 'regular-original.exe'
$gap = [Action]{ [IO.File]::Move($regularStage, $regularOriginal); [IO.File]::WriteAllBytes($regularStage, $helperBytes) }
$rejected = $false
try { [void](InvokeBootstrap $test RunForTest $regularStage $helperBytes $hash (Request $regularVictim) $gap) } catch { $rejected = $true }
$checks.sameContentReplacement = $rejected -and (Test-Path -LiteralPath $regularStage) -and (Test-Path -LiteralPath (Join-Path $regularVictim 'keep')) -and ((Get-FileHash -Algorithm SHA256 $regularStage).Hash -ceq $hash)
# Substitute a final symbolic link to a separately owned same-content sentinel.
$linkVictim = Join-Path $Root 'link-victim'; New-Item -ItemType Directory $linkVictim | Out-Null
[IO.File]::WriteAllText((Join-Path $linkVictim 'keep'), 'keep')
$linkStage = Join-Path $Root 'link-helper.exe'; $linkOriginal = Join-Path $Root 'link-original.exe'; $outside = Join-Path $Root 'outside-helper.exe'
[IO.File]::WriteAllBytes($outside, $helperBytes)
$linkGap = [Action]{ [IO.File]::Move($linkStage, $linkOriginal); New-Item -ItemType SymbolicLink -Path $linkStage -Target $outside -ErrorAction Stop | Out-Null }
$linkRejected = $false
try { [void](InvokeBootstrap $test RunForTest $linkStage $helperBytes $hash (Request $linkVictim) $linkGap) } catch { $linkRejected = $true }
$checks.finalSymlink = $linkRejected -and (Test-Path -LiteralPath $outside) -and (Test-Path -LiteralPath (Join-Path $linkVictim 'keep')) -and ((Get-FileHash -Algorithm SHA256 $outside).Hash -ceq $hash) -and ((Get-Item -Force -LiteralPath $linkStage).LinkType -eq 'SymbolicLink')
# Replace an ancestor directory with a junction while the original write
# handle is closed. The reopened same-content file has a different file ID.
$parentVictim = Join-Path $Root 'parent-victim'; New-Item -ItemType Directory $parentVictim | Out-Null
[IO.File]::WriteAllText((Join-Path $parentVictim 'keep'), 'keep')
$stageParent = Join-Path $Root 'stage-parent'; $movedParent = Join-Path $Root 'stage-parent-original'; $redirect = Join-Path $Root 'redirect'
New-Item -ItemType Directory $stageParent, $redirect | Out-Null
$redirectExe = Join-Path $redirect 'helper.exe'; [IO.File]::WriteAllBytes($redirectExe, $helperBytes)
$parentStage = Join-Path $stageParent 'helper.exe'
$parentGap = [Action]{ Move-Item -LiteralPath $stageParent -Destination $movedParent -ErrorAction Stop; New-Item -ItemType Junction -Path $stageParent -Target $redirect -ErrorAction Stop | Out-Null }
$parentRejected = $false
try { [void](InvokeBootstrap $test RunForTest $parentStage $helperBytes $hash (Request $parentVictim) $parentGap) } catch { $parentRejected = $true }
$checks.ancestorJunction = $parentRejected -and (Test-Path -LiteralPath $redirectExe) -and (Test-Path -LiteralPath (Join-Path $parentVictim 'keep')) -and ((Get-FileHash -Algorithm SHA256 $redirectExe).Hash -ceq $hash) -and ((Get-Item -Force -LiteralPath $stageParent).LinkType -eq 'Junction')
$checks | ConvertTo-Json
if (@($checks.Values | Where-Object { !$_ }).Count -ne 0) { throw 'Bootstrap identity control failed' }
