# Compila com o SDK local desta entrega ou com o SDK instalado no computador.
$ErrorActionPreference = 'Stop'
$sdk = Join-Path $PSScriptRoot '..\..\work\sdk\dotnet.exe'
if (!(Test-Path $sdk)) { $sdk = 'dotnet.exe' }
& $sdk build (Join-Path $PSScriptRoot 'SkydiveFreefall.csproj') -c Release
if ($LASTEXITCODE -ne 0) { throw 'Falha na compilação. Confira se o SDK .NET 8 está disponível.' }
