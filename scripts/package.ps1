param([string]$BinDirectory = '', [string]$OutputDirectory = '')
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$bin = if ($BinDirectory) { [IO.Path]::GetFullPath($BinDirectory) } else { Join-Path $root 'build/service-bin' }
$workspace = Split-Path (Split-Path $root -Parent) -Parent
$output = if ($OutputDirectory) { [IO.Path]::GetFullPath($OutputDirectory) } else { Join-Path $workspace 'outputs/region-launcher-unified' }
$app = Join-Path $output 'app'
$docs = Join-Path $output 'docs'
$packages = Join-Path $output 'packages'
$licenses = Join-Path $app 'licenses'
$protocols = foreach ($component in 'RegionSession.exe','RegionNetworkService.exe') {
    $protocol = & (Join-Path $bin $component) --network-protocol
    if ($LASTEXITCODE -ne 0 -or @($protocol).Count -ne 1 -or $protocol -notmatch '^[1-9][0-9]*$') {
        throw "Could not verify the network protocol of $component"
    }
    $protocol
}
if ($protocols[0] -ne $protocols[1]) { throw 'Session and service network protocols differ' }
$version = ([xml](Get-Content "$root/src/RegionLauncher.csproj" -Raw)).Project.PropertyGroup.Version
New-Item -ItemType Directory -Force -Path $app,$docs,$packages,$licenses | Out-Null
$clientFiles = @(Get-Content -LiteralPath "$bin/client-files.txt" | ForEach-Object { $_.Replace('\','/') } | Where-Object { $_ -notlike '*.pdb' })
foreach ($required in 'RegionLauncher.exe','coreclr.dll','hostfxr.dll','hostpolicy.dll','System.Windows.Forms.dll','PresentationFramework.dll') {
    if ($required -notin $clientFiles) { throw "Missing standalone client dependency: $required" }
}
$files = $clientFiles + @('RegionSession.exe','RegionHook.dll','RegionHook32.dll','RegionInject32.exe','RegionInject64.exe','RegionProbe.exe','RegionProbe32.exe','DnsProbe.exe','DnsProbe32.exe')
foreach ($file in $files) {
    $from = Join-Path $bin $file; $to = Join-Path $app $file
    if (!(Test-Path $to) -or (Get-FileHash $from).Hash -ne (Get-FileHash $to).Hash) {
        [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($to)) | Out-Null
        Copy-Item -LiteralPath $from -Destination $to -Force
    }
}
if (Test-Path "$bin/proxy") {
    New-Item -ItemType Directory -Force -Path "$app/proxy" | Out-Null
    foreach ($item in Get-ChildItem "$bin/proxy" -File) {
        $to = Join-Path "$app/proxy" $item.Name
        if (!(Test-Path $to) -or (Get-FileHash $item.FullName).Hash -ne (Get-FileHash $to).Hash) {
            Copy-Item -LiteralPath $item.FullName -Destination $to -Force
        }
    }
}
Get-ChildItem "$root/vendor/dotnet-runtime" -Filter *.txt -File | Copy-Item -Destination $licenses -Force
Copy-Item -LiteralPath "$root/LICENSE" -Destination "$licenses/RegionLauncher-MIT.txt" -Force
Copy-Item -LiteralPath "$root/vendor/yamldotnet/LICENSE.txt" -Destination "$licenses/YamlDotNet-MIT.txt" -Force
Copy-Item -LiteralPath "$root/vendor/antdui/LICENSE.txt" -Destination "$licenses/AntdUI-Apache-2.0.txt" -Force
Copy-Item -LiteralPath "$root/vendor/detours/LICENSE.md" -Destination "$licenses/Detours-MIT.txt" -Force
Copy-Item -LiteralPath "$root/vendor/proxybridge/LICENSE" -Destination "$licenses/ProxyBridge-MIT.txt" -Force
Copy-Item -LiteralPath "$root/vendor/windivert/WinDivert-2.2.2-A/LICENSE" -Destination "$licenses/WinDivert-LICENSE.txt" -Force
Copy-Item -LiteralPath "$root/README.md" -Destination "$output/使用说明.md" -Force
Copy-Item -LiteralPath "$root/CHANGELOG.md","$root/LICENSE" -Destination $output -Force
Get-ChildItem -LiteralPath "$root/docs" -Filter '*.md' -File | Copy-Item -Destination $docs -Force
& (Join-Path $PSScriptRoot 'package_service.ps1') -BinDirectory $bin -OutputDirectory $output
Push-Location $root
try {
    $commit = git rev-parse HEAD
    Set-Content -LiteralPath "$docs/build-commit.txt" -Value $commit -Encoding utf8
} finally { Pop-Location }
$hashFiles = @($files)
if (Test-Path "$app/proxy/mihomo.exe") { $hashFiles += 'proxy/mihomo.exe' }
$hashes = foreach ($file in $hashFiles) { $hash = Get-FileHash -LiteralPath (Join-Path $app $file) -Algorithm SHA256; "$($hash.Hash.ToLowerInvariant())  app/$file" }
$serviceFiles = @(Get-ChildItem -LiteralPath (Join-Path $output 'install') -File -Recurse) + @(Get-ChildItem -LiteralPath $output -Filter '*.cmd' -File)
$hashes += foreach ($file in $serviceFiles) { $hash = Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256; "$($hash.Hash.ToLowerInvariant())  $([IO.Path]::GetRelativePath($output,$file.FullName).Replace('\','/'))" }
Set-Content -LiteralPath "$output/SHA256SUMS.txt" -Value $hashes -Encoding utf8
# Assemble a clean package. Never zip the live app/data (browser sessions or node secrets).
$stage = Join-Path "$root/build" ('package-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path "$stage/app" -Force | Out-Null
try {
foreach ($file in $files) {
    $target = Join-Path "$stage/app" $file
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target)) | Out-Null
    Copy-Item -LiteralPath "$app/$file" -Destination $target
}
Copy-Item -LiteralPath $licenses -Destination "$stage/app" -Recurse
New-Item -ItemType Directory -Path "$stage/app/proxy" -Force | Out-Null
foreach ($name in 'mihomo.exe','LICENSE') { Copy-Item -LiteralPath "$app/proxy/$name" -Destination "$stage/app/proxy" }
# Publish source documentation only; the live output may contain local diagnostics.
New-Item -ItemType Directory -Path "$stage/docs" -Force | Out-Null
Get-ChildItem -LiteralPath "$root/docs" -Filter '*.md' -File | Copy-Item -Destination "$stage/docs"
Copy-Item -LiteralPath "$docs/build-commit.txt" -Destination "$stage/docs"
Copy-Item -LiteralPath (Join-Path $output 'install') -Destination $stage -Recurse
Get-ChildItem -LiteralPath $output -Filter '*.cmd' -File | Copy-Item -Destination $stage
Copy-Item -LiteralPath "$output/使用说明.md","$output/SHA256SUMS.txt" -Destination $stage
Copy-Item -LiteralPath "$root/CHANGELOG.md","$root/LICENSE" -Destination $stage
Compress-Archive -LiteralPath "$stage/app","$stage/docs","$stage/install","$stage/安装或更新后台服务.cmd","$stage/卸载后台服务.cmd","$stage/使用说明.md","$stage/SHA256SUMS.txt","$stage/CHANGELOG.md","$stage/LICENSE" -DestinationPath "$packages/RegionLauncher-$version-win-x64.zip" -Force
} finally {
    $resolvedStage = [IO.Path]::GetFullPath($stage)
    $buildRoot = [IO.Path]::GetFullPath((Join-Path $root 'build')) + [IO.Path]::DirectorySeparatorChar
    if (!$resolvedStage.StartsWith($buildRoot, [StringComparison]::OrdinalIgnoreCase) -or
        [IO.Path]::GetFileName($resolvedStage) -notmatch '^package-[0-9a-f]{32}$') { throw 'Unexpected package staging directory' }
    Remove-Item -LiteralPath $resolvedStage -Recurse -Force
}
& (Join-Path $PSScriptRoot 'package_installer.ps1') -Zip "$packages/RegionLauncher-$version-win-x64.zip" -Version $version
Write-Output "Packaged: $output"
