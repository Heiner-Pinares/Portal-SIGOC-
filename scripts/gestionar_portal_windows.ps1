[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("start", "stop", "restart", "status", "logs")]
    [string]$Action,
    [ValidateRange(1, 65535)][int]$Port = 8009,
    [string]$TaskName = "SIGOC-Portal-8009",
    [string]$RuntimeRoot = "C:\ProgramData\SIGOC-Portal-8009"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0

$ProjectRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "windows-common.ps1")

$LogDirectory = Join-Path $RuntimeRoot "logs"
$RunDirectory = Join-Path $RuntimeRoot "run"
$StopFile = Join-Path $RunDirectory "stop.requested"
$PidFile = Join-Path $RunDirectory "waitress.pid"

function Get-PortalTask {
    return Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
}

function Stop-SigocWaitressSafely {
    $candidateIds = @()
    if (Test-Path -LiteralPath $PidFile -PathType Leaf) {
        $rawProcessId = (Get-Content -Raw -LiteralPath $PidFile).Trim()
        if ($rawProcessId -match "^\d+$") {
            $candidateIds += [int]$rawProcessId
        }
    }

    foreach ($listener in @(Get-SigocListener -Port $Port)) {
        if ($candidateIds -notcontains [int]$listener.OwningProcess) {
            $candidateIds += [int]$listener.OwningProcess
        }
    }

    foreach ($processId in $candidateIds) {
        if (Test-SigocWaitressProcess -ProcessId $processId -ProjectRoot $ProjectRoot -Port $Port) {
            Write-Host "Deteniendo Waitress SIGOC PID $processId..."
            Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
        }
        else {
            Write-Warning "No se detuvo PID $processId porque no coincide con Waitress SIGOC del puerto $Port."
        }
    }
}

function Start-Portal {
    $task = Get-PortalTask
    if ($null -eq $task) {
        throw "No existe la tarea $TaskName. Ejecute primero scripts\publicar_portal_windows.ps1 como administrador."
    }

    New-Item -ItemType Directory -Force -Path $RunDirectory | Out-Null
    Remove-Item -LiteralPath $StopFile -Force -ErrorAction SilentlyContinue

    $listeners = @(Get-SigocListener -Port $Port)
    if ($listeners.Count -gt 0) {
        $validListener = $false
        foreach ($listener in $listeners) {
            if (Test-SigocWaitressProcess -ProcessId ([int]$listener.OwningProcess) -ProjectRoot $ProjectRoot -Port $Port) {
                $validListener = $true
            }
        }
        if ($validListener) {
            Write-Host "SIGOC ya esta escuchando en el puerto $Port."
            return
        }
        throw "El puerto $Port esta ocupado por otro proceso. No se inicio SIGOC."
    }

    Start-ScheduledTask -TaskName $TaskName
    for ($second = 0; $second -lt 45; $second++) {
        Start-Sleep -Seconds 1
        if (@(Get-SigocListener -Port $Port).Count -gt 0) {
            Write-Host "SIGOC iniciado en http://0.0.0.0:$Port"
            return
        }
    }
    throw "La tarea inicio, pero el puerto $Port no abrio en 45 segundos. Ejecute portal.cmd logs."
}

function Stop-Portal {
    New-Item -ItemType Directory -Force -Path $RunDirectory | Out-Null
    Set-Content -LiteralPath $StopFile -Value (Get-Date).ToString("o") -Encoding ASCII

    # El ejecutor Waitress observa el archivo y cierra servidor, hilos y pools Oracle.
    for ($second = 0; $second -lt 15; $second++) {
        if (@(Get-SigocListener -Port $Port).Count -eq 0) {
            break
        }
        Start-Sleep -Seconds 1
    }
    if (@(Get-SigocListener -Port $Port).Count -gt 0) {
        Write-Warning "Waitress no cerro en 15 segundos; se usara la terminacion de respaldo."
        Stop-SigocWaitressSafely
    }

    for ($second = 0; $second -lt 20; $second++) {
        Start-Sleep -Seconds 1
        $task = Get-PortalTask
        if (($null -eq $task) -or ($task.State -ne "Running")) {
            Write-Host "SIGOC detenido. No volvera a iniciar hasta ejecutar portal.cmd start."
            return
        }
    }

    $task = Get-PortalTask
    if (($null -ne $task) -and ($task.State -eq "Running")) {
        Stop-ScheduledTask -TaskName $TaskName
    }
    Write-Host "SIGOC detenido. No volvera a iniciar hasta ejecutar portal.cmd start."
}

function Show-Status {
    $task = Get-PortalTask
    Write-Host "Nombre de tarea : $TaskName"
    if ($null -eq $task) {
        Write-Host "Estado de tarea : NO REGISTRADA"
        Write-Host "Puerto          : $Port (cerrado)"
        Write-Host "Logs            : $LogDirectory"
        return
    }

    $taskInfo = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Host "Estado de tarea : $($task.State)"
    Write-Host "Ultimo inicio   : $($taskInfo.LastRunTime)"
    Write-Host ("Ultimo resultado: {0} (0x{0:X8})" -f [int]$taskInfo.LastTaskResult)
    Write-Host "Puerto configurado: $Port"

    $listeners = @(Get-SigocListener -Port $Port)
    if ($listeners.Count -eq 0) {
        Write-Host "Puerto          : cerrado"
        Write-Host "PID             : no disponible"
    }
    else {
        $processIds = @($listeners | Select-Object -ExpandProperty OwningProcess -Unique)
        Write-Host "Puerto          : abierto"
        Write-Host "PID             : $($processIds -join ', ')"
    }
    Write-Host "Logs            : $LogDirectory"
    Write-Host "Detencion manual: $(Test-Path -LiteralPath $StopFile -PathType Leaf)"
}

function Show-Logs {
    if (-not (Test-Path -LiteralPath $LogDirectory -PathType Container)) {
        Write-Host "Aun no existe la carpeta de logs: $LogDirectory"
        return
    }

    $latestServiceLog = Get-ChildItem -LiteralPath $LogDirectory -Filter "service-*.log" -File |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if ($null -ne $latestServiceLog) {
        Write-Host "`n===== $($latestServiceLog.FullName) ====="
        Get-Content -LiteralPath $latestServiceLog.FullName -Tail 200
    }

    foreach ($pattern in @("waitress-*.err.log", "waitress-*.out.log")) {
        $latest = Get-ChildItem -LiteralPath $LogDirectory -Filter $pattern -File |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 1
        if (($null -ne $latest) -and ($latest.Length -gt 0)) {
            Write-Host "`n===== $($latest.FullName) ====="
            Get-Content -LiteralPath $latest.FullName -Tail 200
        }
    }
}

switch ($Action.ToLowerInvariant()) {
    "start"   { Start-Portal }
    "stop"    { Stop-Portal }
    "restart" { Stop-Portal; Start-Portal }
    "status"  { Show-Status }
    "logs"    { Show-Logs }
}
