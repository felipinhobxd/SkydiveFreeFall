# Baixa os instaladores de prerequisitos que ficam embutidos no setup.
# Rode antes de compilar o instalador (ISCC.exe .\SkydiveFreefall.iss).
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$destino = Join-Path $PSScriptRoot 'redist'
New-Item -ItemType Directory -Force -Path $destino | Out-Null

# O link do .NET 8.0.34 e fixo e o hash SHA-256 confere. O bootstrapper do
# WebView2 e "evergreen" (o link sempre entrega a versao atual), por isso nao
# tem hash fixo aqui; o instalador confere a presenca do runtime depois.
$itens = @(
    @{ Nome = 'windowsdesktop-runtime-win-x64.exe'
       Url = 'https://builds.dotnet.microsoft.com/dotnet/WindowsDesktop/8.0.34/windowsdesktop-runtime-8.0.34-win-x64.exe'
       Sha256 = '37aa8a02acc1973ddd7e3de993a02007ccef26b48fa35b09d087fa8ab4602795' },
    @{ Nome = 'MicrosoftEdgeWebView2Setup.exe'
       Url = 'https://go.microsoft.com/fwlink/p/?LinkId=2124703'
       Sha256 = '' }
)
foreach ($item in $itens) {
    $arquivo = Join-Path $destino $item.Nome
    if (Test-Path $arquivo) {
        $hash = (Get-FileHash $arquivo -Algorithm SHA256).Hash.ToLower()
        if (-not $item.Sha256 -or $hash -eq $item.Sha256) { Write-Host "ok: $($item.Nome)"; continue }
    }
    Write-Host "baixando $($item.Nome)..."
    Invoke-WebRequest -Uri $item.Url -OutFile $arquivo -UseBasicParsing
    $hash = (Get-FileHash $arquivo -Algorithm SHA256).Hash.ToLower()
    if ($item.Sha256 -and $hash -ne $item.Sha256) {
        Remove-Item $arquivo -Force
        throw "SHA-256 nao confere para $($item.Nome) (obtido $hash)"
    }
    Write-Host "  ok: $($item.Nome) (sha256 $hash)"
}
