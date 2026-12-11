param([switch]$ParaCompartilhar)

$dir = Join-Path $PSScriptRoot 'Code\Alteração'
$exe = Join-Path $dir 'StatusManager.exe'
$xlsx = Join-Path $dir 'Dados.xlsx'
$errors = 0

function Write-Check([bool]$Passed, [string]$Success, [string]$Failure) {
    if ($Passed) {
        Write-Host "[OK]     $Success" -ForegroundColor Green
    } else {
        Write-Host "[ERRO]   $Failure" -ForegroundColor Red
        $script:errors++
    }
}

Write-Host 'StatusManager | Verificação da instalação' -ForegroundColor Cyan
Write-Host ''
Write-Host '1. Prontidão para uso' -ForegroundColor Cyan

$hasDir = Test-Path -LiteralPath $dir -PathType Container
Write-Check $hasDir 'Pasta Code\Alteração encontrada.' 'Pasta Code\Alteração ausente. Extraia o pacote completo.'
$chrome = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
) | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
Write-Check ([bool]$chrome) 'Google Chrome encontrado.' 'Google Chrome ausente. Instale o Chrome para usar o StatusManager.'

if ($hasDir) {
    Write-Check (Test-Path -LiteralPath $exe -PathType Leaf) 'StatusManager.exe encontrado.' 'Restaure StatusManager.exe em Code\Alteração.'
    $hasWorkbook = Test-Path -LiteralPath $xlsx -PathType Leaf
    Write-Check $hasWorkbook 'Dados.xlsx encontrado.' 'Restaure Dados.xlsx em Code\Alteração.'

    $probe = Join-Path $dir ('.statusmanager-write-' + [guid]::NewGuid().ToString('N') + '.tmp')
    try {
        $stream = [IO.File]::Open($probe, 'CreateNew', 'Write', 'None')
        $stream.Dispose()
        Remove-Item -LiteralPath $probe -ErrorAction Stop
        Write-Check $true 'A pasta permite gravação.' ''
    } catch {
        Write-Check $false '' 'Falha no teste de gravação em Code\Alteração. Verifique as permissões da pasta.'
    }

    if ($hasWorkbook) {
        $isWorkbookReady = $false
        try {
            $stream = [IO.File]::Open($xlsx, 'Open', 'ReadWrite', 'None')
            $stream.Dispose()
            $isWorkbookReady = $true
            Write-Check $true 'Dados.xlsx está disponível para edição.' ''
        } catch [UnauthorizedAccessException] {
            Write-Check $false '' 'Sem permissão para editar Dados.xlsx. Verifique as permissões e o atributo somente leitura.'
        } catch [IO.IOException] {
            Write-Check $false '' 'Dados.xlsx está indisponível para edição. Se estiver aberto no Excel, salve e feche o arquivo.'
        }

        if ($isWorkbookReady) {
            $zip = $null
            $reader = $null
            try {
                Add-Type -AssemblyName System.IO.Compression.FileSystem -ErrorAction Stop
                $zip = [IO.Compression.ZipFile]::OpenRead($xlsx)
                $entry = $zip.GetEntry('xl/workbook.xml')
                if ($null -eq $entry) { throw 'Estrutura de planilha ausente.' }
                $reader = [Xml.XmlReader]::Create($entry.Open(), [Xml.XmlReaderSettings]@{ CloseInput = $true })
                $document = New-Object Xml.XmlDocument
                $document.Load($reader)
                $names = @($document.SelectNodes("/*[local-name()='workbook']/*[local-name()='sheets']/*[local-name()='sheet']") |
                    ForEach-Object { $_.GetAttribute('name') })
                $missing = @('Sheet1', 'Detalhes', 'Cadastrar') | Where-Object { $_ -notin $names }
                Write-Check (-not $missing) 'Abas Sheet1, Detalhes e Cadastrar encontradas.' "Abas ausentes em Dados.xlsx: $($missing -join ', ')."
            } catch {
                Write-Check $false '' 'Não foi possível ler a estrutura de Dados.xlsx. Confira se o arquivo abre no Excel.'
            } finally {
                if ($reader) { $reader.Dispose() }
                if ($zip) { $zip.Dispose() }
            }
        }
    }
}

Write-Host ''
Write-Host '2. Compartilhamento da pasta' -ForegroundColor Cyan
$scanErrors = @()
$files = @(Get-ChildItem -LiteralPath $PSScriptRoot -Recurse -Force -File -ErrorAction SilentlyContinue -ErrorVariable scanErrors)
$credentials = @($files | Where-Object { $_.Name -match '^\.env(\..+)?$' }).Count
$logs = @($files | Where-Object { $_.Name -match '\.log(\.\d+)?$' }).Count
$canShare = ($credentials + $logs -eq 0 -and $scanErrors.Count -eq 0)

if ($canShare) {
    Write-Host '[OK]     Nenhum arquivo .env ou log foi encontrado.' -ForegroundColor Green
} else {
    if ($credentials + $logs -gt 0) {
        Write-Host "[AVISO]  Arquivos locais detectados: credenciais .env ($credentials) e logs ($logs)." -ForegroundColor Yellow
    }
    if ($scanErrors.Count -gt 0) {
        Write-Host '[AVISO]  Algumas pastas não puderam ser verificadas.' -ForegroundColor Yellow
    }
    Write-Host '         Para distribuir, use uma cópia limpa que também esteja sem dados de trabalho.'
}

Write-Host ''
if ($errors -gt 0) {
    Write-Host "Uso local: corrija $errors item(ns) marcado(s) como ERRO." -ForegroundColor Red
} else {
    Write-Host 'Uso local: verificações de instalação aprovadas.' -ForegroundColor Green
}
if (-not $canShare) {
    Write-Host 'Compartilhamento: não envie esta pasta.' -ForegroundColor Yellow
    if ($ParaCompartilhar -and $errors -eq 0) { exit 2 }
}
if ($errors -gt 0) { exit 1 }
exit 0
