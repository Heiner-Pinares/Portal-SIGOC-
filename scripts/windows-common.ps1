function Get-SigocEnvValue {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$ProjectRoot
    )

    $envFile = Join-Path $ProjectRoot ".env"
    if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) {
        return $null
    }

    $pattern = "^\s*" + [Regex]::Escape($Name) + "\s*=(.*)$"
    $matchLine = Get-Content -LiteralPath $envFile |
        Where-Object { $_ -match $pattern } |
        Select-Object -Last 1
    if ($null -eq $matchLine) {
        return $null
    }

    $value = ([Regex]::Match($matchLine, $pattern).Groups[1].Value).Trim()
    return $value.Trim('"').Trim("'")
}

function Import-SigocSecretFile {
    param(
        [Parameter(Mandatory = $true)][string]$FileVariable,
        [Parameter(Mandatory = $true)][string]$TargetVariable,
        [Parameter(Mandatory = $true)][string]$ProjectRoot,
        [bool]$Required = $false
    )

    $configuredPath = [Environment]::GetEnvironmentVariable($FileVariable, "Process")
    if ([string]::IsNullOrWhiteSpace($configuredPath)) {
        $configuredPath = Get-SigocEnvValue -Name $FileVariable -ProjectRoot $ProjectRoot
    }

    if (-not [string]::IsNullOrWhiteSpace($configuredPath)) {
        if (-not [IO.Path]::IsPathRooted($configuredPath)) {
            $configuredPath = Join-Path $ProjectRoot $configuredPath
        }
        if (-not (Test-Path -LiteralPath $configuredPath -PathType Leaf)) {
            throw "No existe el archivo configurado en $FileVariable`: $configuredPath"
        }

        $rawSecret = Get-Content -Raw -LiteralPath $configuredPath
        if ($null -eq $rawSecret) {
            throw "El archivo configurado en $FileVariable esta vacio: $configuredPath"
        }
        $secretValue = $rawSecret.TrimEnd("`r", "`n")
        if ([string]::IsNullOrEmpty($secretValue)) {
            throw "El archivo configurado en $FileVariable esta vacio: $configuredPath"
        }

        [Environment]::SetEnvironmentVariable($TargetVariable, $secretValue, "Process")
        Write-Host "$TargetVariable cargado desde archivo protegido."
        return
    }

    $currentValue = [Environment]::GetEnvironmentVariable($TargetVariable, "Process")
    if ($Required -and [string]::IsNullOrWhiteSpace($currentValue)) {
        throw "Configure $FileVariable en .env antes de iniciar SIGOC."
    }
}

function Import-SigocSecrets {
    param([Parameter(Mandatory = $true)][string]$ProjectRoot)

    $demoValue = Get-SigocEnvValue -Name "SIGOC_DEMO_MODE" -ProjectRoot $ProjectRoot
    $demoMode = @("1", "true", "yes", "on") -contains ([string]$demoValue).ToLowerInvariant()

    Import-SigocSecretFile -FileVariable "APP_SECRET_KEY_FILE" -TargetVariable "APP_SECRET_KEY" `
        -ProjectRoot $ProjectRoot -Required $true
    Import-SigocSecretFile -FileVariable "PVUDB_PASSWORD_FILE" -TargetVariable "PVUDB_PASSWORD" `
        -ProjectRoot $ProjectRoot -Required (-not $demoMode)
    Import-SigocSecretFile -FileVariable "DWO_PASSWORD_FILE" -TargetVariable "DWO_PASSWORD" `
        -ProjectRoot $ProjectRoot -Required (-not $demoMode)
}

function Assert-SigocProject {
    param([Parameter(Mandatory = $true)][string]$ProjectRoot)

    $requiredFiles = @(
        (Join-Path $ProjectRoot ".env"),
        (Join-Path $ProjectRoot "wsgi.py"),
        (Join-Path $ProjectRoot ".venv\Scripts\python.exe")
    )
    foreach ($requiredFile in $requiredFiles) {
        if (-not (Test-Path -LiteralPath $requiredFile -PathType Leaf)) {
            throw "Falta el archivo requerido: $requiredFile"
        }
    }
}

function Write-SigocLog {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Message,
        [ValidateSet("INFO", "WARN", "ERROR")][string]$Level = "INFO"
    )

    $line = "{0} [{1}] {2}" -f (Get-Date).ToString("yyyy-MM-dd HH:mm:ss.fff"), $Level, $Message
    Add-Content -LiteralPath $Path -Value $line -Encoding UTF8
}

function Get-SigocListener {
    param([Parameter(Mandatory = $true)][int]$Port)

    try {
        return @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction Stop)
    }
    catch {
        return @()
    }
}

function Test-SigocWaitressProcess {
    param(
        [Parameter(Mandatory = $true)][int]$ProcessId,
        [Parameter(Mandatory = $true)][string]$ProjectRoot,
        [Parameter(Mandatory = $true)][int]$Port
    )

    try {
        $record = Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction Stop
        if ($null -eq $record) {
            return $false
        }

        $expectedPython = [IO.Path]::GetFullPath((Join-Path $ProjectRoot ".venv\Scripts\python.exe"))
        $actualPython = [IO.Path]::GetFullPath([string]$record.ExecutablePath)
        $commandLine = [string]$record.CommandLine

        $usesWaitressCli = ($commandLine -match "(?i)(^|\s)-m\s+waitress(\s|$)") -and
            ($commandLine -like "*0.0.0.0`:$Port*") -and
            ($commandLine -like "*wsgi:app*")
        $usesSigocRunner = ($commandLine -like "*run_waitress.py*") -and
            ($commandLine -match "(?i)--port\s+$Port(\s|$)")

        return ($actualPython -ieq $expectedPython) -and ($usesWaitressCli -or $usesSigocRunner)
    }
    catch {
        return $false
    }
}

function Remove-SigocOldLogs {
    param(
        [Parameter(Mandatory = $true)][string]$LogDirectory,
        [int]$RetentionDays = 30,
        [int]$MaximumFiles = 120
    )

    if (-not (Test-Path -LiteralPath $LogDirectory -PathType Container)) {
        return
    }

    $cutoff = (Get-Date).AddDays(-$RetentionDays)
    Get-ChildItem -LiteralPath $LogDirectory -File -ErrorAction SilentlyContinue |
        Where-Object { $_.LastWriteTime -lt $cutoff } |
        Remove-Item -Force -ErrorAction SilentlyContinue

    $remaining = @(Get-ChildItem -LiteralPath $LogDirectory -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending)
    if ($remaining.Count -gt $MaximumFiles) {
        $remaining | Select-Object -Skip $MaximumFiles |
            Remove-Item -Force -ErrorAction SilentlyContinue
    }
}
