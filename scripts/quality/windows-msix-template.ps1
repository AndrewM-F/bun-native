# Hosted packaging control for the real signed Solid template. No registration,
# execution or installation. Never use the publisher's production certificate.
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:SIGNING_KIND -ne 'throwaway') {
  throw 'MSIX control requires the disposable hosted Windows signing identity'
}
if ($env:SIGNING_IDENTITY -notmatch '^[0-9A-Fa-f]{40}$') { throw 'Expected a signing thumbprint' }
$cert = Get-Item -LiteralPath "Cert:\CurrentUser\My\$env:SIGNING_IDENTITY"
if ($cert.Subject -ne 'CN=Bun Native CI Throwaway Code Signing') { throw 'Unexpected publisher' }

$sdk = Split-Path -Parent $env:GPUI_FXC_PATH
$pack = Join-Path $sdk 'makeappx.exe'
$sign = Join-Path $sdk 'signtool.exe'
$work = Join-Path $env:RUNNER_TEMP 'signed-template'
$build = Join-Path $work 'build'
$stage = Join-Path $work 'msix-stage'
$unpacked = Join-Path $work 'msix-roundtrip'
$package = Join-Path $work 'template.msix'
$assets = Join-Path $stage 'Assets'
New-Item -ItemType Directory $stage, $assets | Out-Null
$files = @('application.exe', 'bun-native-host.exe')
$digests = @{}
foreach ($name in $files) {
  $source = Join-Path $build $name
  $signature = Get-AuthenticodeSignature -LiteralPath $source
  if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Thumbprint -ne $cert.Thumbprint) {
    throw "Expected a signed template binary for $name"
  }
  $digests[$name] = (Get-FileHash -Algorithm SHA256 -LiteralPath $source).Hash
  Copy-Item -LiteralPath $source -Destination $stage
}

# Generate the three required fixture logos without a new image dependency.
Add-Type -AssemblyName System.Drawing
foreach ($size in 44, 50, 150) {
  $bitmap = [System.Drawing.Bitmap]::new($size, $size)
  try {
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    try { $graphics.Clear([System.Drawing.Color]::MidnightBlue) } finally { $graphics.Dispose() }
    $bitmap.Save((Join-Path $assets "Logo$size.png"), [System.Drawing.Imaging.ImageFormat]::Png)
  } finally { $bitmap.Dispose() }
}
@'
<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
  xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
  xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
  IgnorableNamespaces="uap rescap">
  <Identity Name="BunNative.Template" ProcessorArchitecture="x64" Version="1.0.1.0"
    Publisher="CN=Bun Native CI Throwaway Code Signing"/>
  <Properties>
    <DisplayName>Bun Native Template</DisplayName>
    <PublisherDisplayName>Bun Native CI</PublisherDisplayName>
    <Logo>Assets\Logo50.png</Logo>
  </Properties>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.17763.0" MaxVersionTested="10.0.20348.0"/>
  </Dependencies>
  <Resources><Resource Language="en-US"/></Resources>
  <Applications>
    <Application Id="Template" Executable="application.exe" EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements DisplayName="Bun Native Template" Description="Bun Native packaging control"
        BackgroundColor="transparent" Square150x150Logo="Assets\Logo150.png" Square44x44Logo="Assets\Logo44.png"/>
    </Application>
  </Applications>
  <Capabilities><rescap:Capability Name="runFullTrust"/></Capabilities>
</Package>
'@ | Set-Content -LiteralPath (Join-Path $stage 'AppxManifest.xml') -Encoding utf8NoBOM

& $pack pack /d $stage /p $package /h SHA256 /no
if ($LASTEXITCODE -ne 0) { throw 'MSIX packaging failed' }
& $sign sign /fd SHA256 /sha1 $cert.Thumbprint $package
if ($LASTEXITCODE -ne 0) { throw 'MSIX signing failed' }
& $sign verify /pa /v $package
if ($LASTEXITCODE -ne 0) { throw 'MSIX signature verification failed' }
& $pack unpack /p $package /d $unpacked /no
if ($LASTEXITCODE -ne 0) { throw 'MSIX extraction failed' }
foreach ($name in $files) {
  $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $unpacked $name)).Hash
  if ($actual -ne $digests[$name]) { throw "MSIX round trip changed $name" }
}
@{
  status = 'passed'
  scope = 'pack-sign-verify-unpack'
  signer = 'throwaway'
  makeAppx = (Get-Item $pack).VersionInfo.FileVersion
  signTool = (Get-Item $sign).VersionInfo.FileVersion
  payloadSha256 = $digests
  packageSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $package).Hash
  packageBytes = (Get-Item $package).Length
} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $env:NATIVE_EVIDENCE 'signed-template/msix.json')
