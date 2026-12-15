[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$ServiceAccount,
    [Parameter(Mandatory = $true)][string]$PublicUrl,
    [ValidateRange(1, 65535)][int]$Port = 8009,
    [ValidateRange(1, 128)][int]$Threads = 8,
    [switch]$AllowInternalHttp,
    [switch]$ConfigureFirewall,
    [switch]$RefreshServiceCredential,
    [string]$TaskName = "SIGOC-Portal-8009",
    [string]$RuntimeRoot = "C:\ProgramData\SIGOC-Portal-8009"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$CommonScript = Join-Path $PSScriptRoot "windows-common.ps1"
$SupervisorScript = Join-Path $PSScriptRoot "iniciar_portal_windows.ps1"
$ManagerScript = Join-Path $PSScriptRoot "gestionar_portal_windows.ps1"
$WaitressRunner = Join-Path $PSScriptRoot "run_waitress.py"
. $CommonScript

function Assert-Administrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "Abra PowerShell como Administrador y vuelva a ejecutar este script."
    }
}

function Set-SigocEnvValue {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$Value
    )

    $envFile = Join-Path $ProjectRoot ".env"
    $lines = New-Object System.Collections.Generic.List[string]
    foreach ($line in @(Get-Content -LiteralPath $envFile)) {
        [void]$lines.Add([string]$line)
    }

    $pattern = "^\s*" + [Regex]::Escape($Name) + "\s*="
    $replaced = $false
    for ($index = 0; $index -lt $lines.Count; $index++) {
        if ($lines[$index] -match $pattern) {
            $lines[$index] = "$Name=$Value"
            $replaced = $true
        }
    }
    if (-not $replaced) {
        [void]$lines.Add("$Name=$Value")
    }

    [IO.File]::WriteAllLines($envFile, $lines, (New-Object Text.UTF8Encoding($false)))
}

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$Description,
        [Parameter(Mandatory = $true)][scriptblock]$Command
    )

    Write-Host "`n== $Description =="
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "$Description fallo con codigo $LASTEXITCODE. Revise la salida anterior."
    }
}

function Grant-DirectoryAccess {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Account,
        [Parameter(Mandatory = $true)][ValidateSet("R", "RX", "M")][string]$Permission,
        [switch]$ReplaceInheritance
    )

    New-Item -ItemType Directory -Force -Path $Path | Out-Null
    if ($ReplaceInheritance) {
        & icacls.exe $Path /inheritance:r | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "No se pudo restringir la herencia de permisos en $Path"
        }
    }

    $accountGrant = "${Account}:(OI)(CI)$Permission"
    & icacls.exe $Path /grant:r $accountGrant `
        "BUILTIN\Administrators:(OI)(CI)F" `
        "NT AUTHORITY\SYSTEM:(OI)(CI)F" | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudieron configurar permisos en $Path para $Account"
    }
}

function Register-SigocTask {
    $powershellArguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$SupervisorScript`" -Port $Port -Threads $Threads -RuntimeRoot `"$RuntimeRoot`""
    $powershellExecutable = Join-Path $PSHOME "powershell.exe"
    $taskAction = New-ScheduledTaskAction -Execute $powershellExecutable -Argument $powershellArguments
    $taskTrigger = New-ScheduledTaskTrigger -AtStartup
    $taskSettings = New-ScheduledTaskSettingsSet `
        -StartWhenAvailable `
        -MultipleInstances IgnoreNew `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit (New-TimeSpan -Seconds 0) `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries

    $existingTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (($null -ne $existingTask) -and
        ($existingTask.Principal.UserId -ieq $ServiceAccount) -and
        (-not $RefreshServiceCredential)) {
        Set-ScheduledTask -TaskName $TaskName -Action $taskAction -Trigger $taskTrigger -Settings $taskSettings | Out-Null
        Write-Host "Tarea $TaskName actualizada conservando la cuenta configurada."
        return
    }

    if ($ServiceAccount.EndsWith('$')) {
        $taskPrincipal = New-ScheduledTaskPrincipal `
            -UserId $ServiceAccount `
            -LogonType ServiceAccount `
            -RunLevel Highest
        $taskDefinition = New-ScheduledTask `
            -Action $taskAction `
            -Trigger $taskTrigger `
            -Settings $taskSettings `
            -Principal $taskPrincipal `
            -Description "SIGOC Flask/Waitress en el puerto $Port"
        Register-ScheduledTask -TaskName $TaskName -InputObject $taskDefinition -Force | Out-Null
        Write-Host "Tarea $TaskName registrada con cuenta administrada."
        return
    }

    $securePassword = Read-Host "Contrasena de $ServiceAccount para la tarea programada" -AsSecureString
    $passwordPointer = [IntPtr]::Zero
    $plainPassword = $null
    try {
        $passwordPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
        $plainPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPointer)
        Register-ScheduledTask `
            -TaskName $TaskName `
            -Action $taskAction `
            -Trigger $taskTrigger `
            -Settings $taskSettings `
            -User $ServiceAccount `
            -Password $plainPassword `
            -RunLevel Highest `
            -Description "SIGOC Flask/Waitress en el puerto $Port" `
            -Force | Out-Null
    }
    finally {
        $plainPassword = $null
        if ($passwordPointer -ne [IntPtr]::Zero) {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPointer)
        }
    }
    Write-Host "Tarea $TaskName registrada. La contrasena no se guardo en archivos ni logs."
}

Assert-Administrator
Assert-SigocProject -ProjectRoot $ProjectRoot

foreach ($requiredScript in @($CommonScript, $SupervisorScript, $ManagerScript, $WaitressRunner)) {
    if (-not (Test-Path -LiteralPath $requiredScript -PathType Leaf)) {
        throw "Falta el script requerido: $requiredScript"
    }
}

$parsedUrl = $null
if (-not [Uri]::TryCreate($PublicUrl, [UriKind]::Absolute, [ref]$parsedUrl)) {
    throw "PublicUrl no es una URL valida. Use, por ejemplo: http://172.19.194.219:$Port"
}
if ($parsedUrl.Scheme -notin @("http", "https")) {
    throw "PublicUrl debe usar http o https."
}
if ($parsedUrl.Port -ne $Port) {
    throw "El puerto de PublicUrl ($($parsedUrl.Port)) no coincide con -Port $Port."
}
if ($parsedUrl.Host -in @("0.0.0.0", "127.0.0.1", "localhost")) {
    throw "PublicUrl debe usar la IP o hostname que utilizaran los equipos de la red."
}
if (($parsedUrl.Scheme -eq "http") -and (-not $AllowInternalHttp)) {
    throw "La URL usa HTTP. Confirme que es una red interna agregando -AllowInternalHttp."
}

$normalizedPublicUrl = $parsedUrl.AbsoluteUri.TrimEnd('/')
Set-SigocEnvValue -Name "APP_ENV" -Value "production"
Set-SigocEnvValue -Name "APP_BASE_URL" -Value $normalizedPublicUrl
Set-SigocEnvValue -Name "SESSION_COOKIE_SECURE" -Value $(if ($parsedUrl.Scheme -eq "https") { "true" } else { "false" })

$demoMode = Get-SigocEnvValue -Name "SIGOC_DEMO_MODE" -ProjectRoot $ProjectRoot
if (@("1", "true", "yes", "on") -contains ([string]$demoMode).ToLowerInvariant()) {
    throw "SIGOC_DEMO_MODE debe ser false para publicar el portal corporativo."
}

Import-SigocSecrets -ProjectRoot $ProjectRoot
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
Set-Location $ProjectRoot

Invoke-Checked -Description "Comprobacion de dependencias" -Command {
    & $Python -m pip check
}
Invoke-Checked -Description "Carga de Flask, Waitress, Oracle y LDAP" -Command {
    & $Python -c "import flask, waitress, oracledb, ldap3; from Crypto.Hash import MD4; from wsgi import app; print('Dependencias y WSGI: OK')"
}
Invoke-Checked -Description "Pruebas automatizadas" -Command {
    & $Python -m pytest -q
}

$oracleCheck = @'
from wsgi import app

pools = app.extensions.get("oracle_pools")
if pools is None:
    print("ERROR: SIGOC esta en modo simulacion; no hay pools Oracle.")
    raise SystemExit(1)

failed = False
for name in ("pvudb", "dwo"):
    result = pools.health(name)
    print(f"{name.upper()}: {result['message']}")
    if not result["ok"]:
        failed = True
pools.close()
raise SystemExit(1 if failed else 0)
'@
Invoke-Checked -Description "Conectividad Oracle de solo lectura" -Command {
    & $Python -c $oracleCheck
}

$existingTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
$listeners = @(Get-SigocListener -Port $Port)
if ($listeners.Count -gt 0) {
    $allOwnedBySigoc = $true
    foreach ($listener in $listeners) {
        if (-not (Test-SigocWaitressProcess -ProcessId ([int]$listener.OwningProcess) -ProjectRoot $ProjectRoot -Port $Port)) {
            $allOwnedBySigoc = $false
        }
    }
    if (($null -eq $existingTask) -or (-not $allOwnedBySigoc)) {
        $owners = @($listeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ", "
        throw "El puerto $Port esta ocupado por PID $owners y no pertenece a la tarea $TaskName. Libere el puerto antes de publicar."
    }

    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $ManagerScript `
        -Action stop -Port $Port -TaskName $TaskName -RuntimeRoot $RuntimeRoot
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo detener la instalacion anterior de SIGOC."
    }
}

$LogDirectory = Join-Path $RuntimeRoot "logs"
$RunDirectory = Join-Path $RuntimeRoot "run"
$InstanceDirectory = Join-Path $ProjectRoot "instance"
$SecretsDirectory = Join-Path $ProjectRoot "secrets"

Grant-DirectoryAccess -Path $RuntimeRoot -Account $ServiceAccount -Permission "M" -ReplaceInheritance
Grant-DirectoryAccess -Path $LogDirectory -Account $ServiceAccount -Permission "M" -ReplaceInheritance
Grant-DirectoryAccess -Path $RunDirectory -Account $ServiceAccount -Permission "M" -ReplaceInheritance
Grant-DirectoryAccess -Path $InstanceDirectory -Account $ServiceAccount -Permission "M"
Grant-DirectoryAccess -Path $SecretsDirectory -Account $ServiceAccount -Permission "R" -ReplaceInheritance

& icacls.exe $ProjectRoot /grant:r "${ServiceAccount}:(OI)(CI)RX" | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "No se pudo conceder lectura y ejecucion del proyecto a $ServiceAccount"
}

if ($ConfigureFirewall) {
    $firewallName = "SIGOC Portal TCP $Port"
    $existingRule = Get-NetFirewallRule -DisplayName $firewallName -ErrorAction SilentlyContinue
    if ($null -eq $existingRule) {
        New-NetFirewallRule `
            -DisplayName $firewallName `
            -Direction Inbound `
            -Action Allow `
            -Protocol TCP `
            -LocalPort $Port `
            -Profile Domain `
            -Description "Acceso interno autorizado al portal SIGOC" | Out-Null
    }
    else {
        Set-NetFirewallRule -DisplayName $firewallName -Enabled True -Action Allow -Profile Domain | Out-Null
        Get-NetFirewallRule -DisplayName $firewallName |
            Get-NetFirewallPortFilter |
            Set-NetFirewallPortFilter -Protocol TCP -LocalPort $Port | Out-Null
    }
    Write-Host "Regla de firewall configurada: $firewallName (perfil Domain)."
}

Register-SigocTask

$StopFile = Join-Path $RunDirectory "stop.requested"
Remove-Item -LiteralPath $StopFile -Force -ErrorAction SilentlyContinue

& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $ManagerScript `
    -Action start -Port $Port -TaskName $TaskName -RuntimeRoot $RuntimeRoot
if ($LASTEXITCODE -ne 0) {
    throw "La tarea fue registrada, pero SIGOC no inicio. Ejecute scripts\portal.cmd logs."
}

& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $ManagerScript `
    -Action status -Port $Port -TaskName $TaskName -RuntimeRoot $RuntimeRoot

Write-Host "`nPublicacion terminada. URL: $normalizedPublicUrl"
Write-Host "Administracion: scripts\portal.cmd status | logs | restart | stop | start"
