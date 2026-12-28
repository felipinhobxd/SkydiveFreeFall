# Baixa os componentes grandes do reconhecimento de voz local (Whisper) que
# nao ficam no Git por causa do limite de 100 MB por arquivo do GitHub.
# O instalador pronto (release) oferece os modelos por download; use este script apenas para
# compilar a partir do codigo-fonte.
#
# Uso (na pasta do projeto):
#   powershell -ExecutionPolicy Bypass -File .\BaixarVoz.ps1
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$destino = Join-Path $PSScriptRoot 'bridge\whisper'
New-Item -ItemType Directory -Force -Path $destino, "$destino\silero", "$destino\vulkan" | Out-Null

function Obter([string]$url, [string]$arquivo, [string]$sha256) {
    if (Test-Path $arquivo) {
        $atual = (Get-FileHash $arquivo -Algorithm SHA256).Hash.ToLower()
        if ($atual -eq $sha256) { Write-Host "ok (ja existe): $arquivo"; return }
    }
    Write-Host "baixando $url"
    Invoke-WebRequest -Uri $url -OutFile $arquivo -UseBasicParsing
    $novo = (Get-FileHash $arquivo -Algorithm SHA256).Hash.ToLower()
    if ($novo -ne $sha256) {
        Remove-Item $arquivo -Force
        throw "SHA-256 nao confere para $arquivo (obtido $novo)"
    }
}

$temp = Join-Path $env:TEMP "skydive-voz-$(Get-Random)"
New-Item -ItemType Directory -Force -Path $temp | Out-Null
try {
    # 1. Binarios do whisper.cpp b5907 para Windows x64.
    $zip = Join-Path $temp 'whisper-bin-x64.zip'
    Obter 'https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip' $zip 'ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b'
    $extraido = Join-Path $temp 'bin'
    Expand-Archive $zip $extraido -Force
    $binarios = 'whisper-cli.exe', 'whisper.dll', 'ggml.dll', 'ggml-base.dll',
        'ggml-cpu-alderlake.dll', 'ggml-cpu-cannonlake.dll', 'ggml-cpu-cascadelake.dll',
        'ggml-cpu-haswell.dll', 'ggml-cpu-icelake.dll', 'ggml-cpu-sandybridge.dll',
        'ggml-cpu-skylakex.dll', 'ggml-cpu-sse42.dll', 'ggml-cpu-x64.dll'
    foreach ($nome in $binarios) {
        $achado = Get-ChildItem $extraido -Recurse -Filter $nome -File | Select-Object -First 1
        if (-not $achado) { throw "nao encontrei $nome dentro de whisper-bin-x64.zip" }
        Copy-Item $achado.FullName (Join-Path $destino $nome) -Force
    }

    # 2. Modelos GGML do Whisper (OpenAI, convertidos pelo whisper.cpp).
    Obter 'https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base-q8_0.bin' `
        (Join-Path $destino 'ggml-base-q8_0.bin') 'c577b9a86e7e048a0b7eada054f4dd79a56bbfa911fbdacf900ac5b567cbb7d9'
    Obter 'https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small-q8_0.bin' `
        (Join-Path $destino 'ggml-small-q8_0.bin') '49c8fb02b65e6049d5fa6c04f81f53b867b5ec9540406812c643f177317f779f'

    # 3. Detector de fala Silero.
    Obter 'https://huggingface.co/ggml-org/whisper-vad/resolve/9ffd54a1e1ee413ddf265af9913beaf518d1639b/ggml-silero-v6.2.0.bin' `
        (Join-Path $destino 'silero\ggml-silero-v6.2.0.bin') '2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987'

    # 4. Motor Vulkan (Whisper.net.Runtime.Vulkan 1.9.6).
    # O Expand-Archive do Windows PowerShell 5.1 so aceita a extensao .zip.
    $nupkg = Join-Path $temp 'vulkan.zip'
    Obter 'https://api.nuget.org/v3-flatcontainer/whisper.net.runtime.vulkan/1.9.6/whisper.net.runtime.vulkan.1.9.6.nupkg' $nupkg 'd2fcb589269d1a70ae164f1402adba977aad3504579dfb50fe993674527be11e'
    $vul = Join-Path $temp 'vulkan'
    Expand-Archive $nupkg $vul -Force
    $pasta = Join-Path $vul 'build\win-x64'
    if (-not (Test-Path $pasta)) { throw 'build/win-x64 nao encontrado no pacote Whisper.net.Runtime.Vulkan' }
    Copy-Item "$pasta\*.dll" "$destino\vulkan" -Force
    Write-Host 'Componentes de voz prontos em bridge\whisper.'
} finally {
    Remove-Item $temp -Recurse -Force -ErrorAction SilentlyContinue
}
