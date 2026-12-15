[CmdletBinding()]
param(
    [ValidateRange(1, 65535)][int]$Port = 8009,
    [ValidateRange(1, 128)][int]$Threads = 8,
    [string]$RuntimeRoot = "C:\ProgramData\SIGOC-Portal-8009",
    [ValidateRange(5, 300)][int]$RestartDelaySeconds = 10
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$CommonScript = Join-Path $PSScriptRoot "windows-common.ps1"
. $CommonScript

$LogDirectory = Join-Path $RuntimeRoot "logs"
$RunDirectory = Join-Path $RuntimeRoot "run"
$StopFile = Join-Path $RunDirectory "stop.requested"
$PidFile = Join-Path $RunDirectory "waitress.pid"
$LockFile = Join-Path $RunDirectory "supervisor.lock"

New-Item -ItemType Directory -Force -Path $LogDirectory, $RunDirectory | Out-Null
$ExecutionStamp = Get-Date -Format "yyyyMMdd-HHmmss-fff"
$ServiceLog = Join-Path $LogDirectory "service-$ExecutionStamp-$PID.log"
$LockStream = $null

try {
    try {
        $LockStream = [IO.File]::Open(
            $LockFile,
            [IO.FileMode]::OpenOrCreate,
            [IO.FileAccess]::ReadWrite,
            [IO.FileShare]::None
        )
    }
    catch {
        Write-SigocLog -Path $ServiceLog -Level "WARN" `
            -Message "Ya existe un supervisor SIGOC activo. No se inicia una segunda instancia."
        exit 0
    }

    Write-SigocLog -Path $ServiceLog -Message "Supervisor SIGOC iniciado. Puerto=$Port; Hilos=$Threads; Proyecto=$ProjectRoot"

    if (Test-Path -LiteralPath $StopFile -PathType Leaf) {
        Write-SigocLog -Path $ServiceLog -Message "Existe una solicitud de detencion. Use portal.cmd start para habilitar el inicio."
        exit 0
    }

    Assert-SigocProject -ProjectRoot $ProjectRoot
    Import-SigocSecrets -ProjectRoot $ProjectRoot
    Set-Location $ProjectRoot

    $Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    $WaitressRunner = Join-Path $PSScriptRoot "run_waitress.py"
    if (-not (Test-Path -LiteralPath $WaitressRunner -PathType Leaf)) {
        throw "Falta el ejecutor Waitress: $WaitressRunner"
    }
    & $Python -c "from wsgi import app; print('WSGI SIGOC verificado')" 2>&1 |
        ForEach-Object { Write-SigocLog -Path $ServiceLog -Message ([string]$_) }
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo cargar wsgi:app. Codigo=$LASTEXITCODE"
    }

    $Attempt = 0
    while (-not (Test-Path -LiteralPath $StopFile -PathType Leaf)) {
        $Attempt++
        Remove-SigocOldLogs -LogDirectory $LogDirectory

        $RunStamp = Get-Date -Format "yyyyMMdd-HHmmss-fff"
        $StdoutLog = Join-Path $LogDirectory "waitress-$RunStamp-$Attempt.out.log"
        $StderrLog = Join-Path $LogDirectory "waitress-$RunStamp-$Attempt.err.log"
        $WaitressArguments = @(
            "`"$WaitressRunner`"",
            "--host",
            "0.0.0.0",
            "--port",
            [string]$Port,
            "--threads",
            [string]$Threads,
            "--stop-file",
            "`"$StopFile`""
        )

        $ServerProcess = $null
        $ExitCode = -1
        try {
            Write-SigocLog -Path $ServiceLog `
                -Message "Iniciando Waitress. Intento=$Attempt; stdout=$StdoutLog; stderr=$StderrLog"
            $ServerProcess = Start-Process `
                -FilePath $Python `
                -ArgumentList $WaitressArguments `
                -WorkingDirectory $ProjectRoot `
                -RedirectStandardOutput $StdoutLog `
                -RedirectStandardError $StderrLog `
                -WindowStyle Hidden `
                -PassThru

            [IO.File]::WriteAllText($PidFile, [string]$ServerProcess.Id, [Text.Encoding]::ASCII)
            Write-SigocLog -Path $ServiceLog -Message "Waitress iniciado. PID=$($ServerProcess.Id)"
            $ServerProcess.WaitForExit()
            $ExitCode = $ServerProcess.ExitCode
        }
        catch {
            Write-SigocLog -Path $ServiceLog -Level "ERROR" -Message "Error al iniciar o supervisar Waitress: $($_.Exception.Message)"
        }
        finally {
            if (Test-Path -LiteralPath $PidFile -PathType Leaf) {
                Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
            }
        }

        if (Test-Path -LiteralPath $StopFile -PathType Leaf) {
            Write-SigocLog -Path $ServiceLog -Message "Waitress detenido de forma controlada. Codigo=$ExitCode"
            break
        }

        Write-SigocLog -Path $ServiceLog -Level "ERROR" `
            -Message "Waitress finalizo inesperadamente. Codigo=$ExitCode. Reinicio en $RestartDelaySeconds segundos."

        for ($Second = 0; $Second -lt $RestartDelaySeconds; $Second++) {
            if (Test-Path -LiteralPath $StopFile -PathType Leaf) {
                break
            }
            Start-Sleep -Seconds 1
        }
    }

    Write-SigocLog -Path $ServiceLog -Message "Supervisor SIGOC finalizado."
}
catch {
    Write-SigocLog -Path $ServiceLog -Level "ERROR" -Message "Fallo fatal del supervisor: $($_.Exception.Message)"
    throw
}
finally {
    if ($null -ne $LockStream) {
        $LockStream.Dispose()
    }
}
