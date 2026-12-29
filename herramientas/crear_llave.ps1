# Crea UNA SOLA VEZ la llave de firma de la app (para que las actualizaciones se instalen encima).
# Uso (PowerShell, desde la carpeta del proyecto):   powershell -ExecutionPolicy Bypass -File herramientas\crear_llave.ps1
# Por defecto la llave va en la carpeta que CONTIENE el proyecto (fuera del repositorio), en "llave\".
param([string]$Carpeta = "")
$ErrorActionPreference = "Stop"

$jdk = $env:JAVA_HOME
if (-not $jdk -or -not (Test-Path "$jdk\bin\keytool.exe")) { $jdk = "C:\Program Files\Eclipse Adoptium\jdk-17.0.21.9-hotspot" }
$keytool = "$jdk\bin\keytool.exe"
if (-not (Test-Path $keytool)) { Write-Host "No encontré keytool.exe. Revisa JAVA_HOME (Java 17)." -ForegroundColor Red; exit 1 }

# La llave se guarda FUERA del proyecto y de OneDrive, para que nunca se suba a GitHub.
$proyecto = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$carpeta = if ($Carpeta) { $Carpeta } else { Join-Path (Split-Path $proyecto -Parent) "llave" }
if ($carpeta.StartsWith($proyecto)) { Write-Host "La llave no puede ir dentro del proyecto (se subiría a GitHub)." -ForegroundColor Red; exit 1 }
$llave = "$carpeta\ota.keystore"
New-Item -ItemType Directory -Force $carpeta | Out-Null
if (Test-Path $llave) { Write-Host "Ya existe $llave. No la reemplaces: perderías las actualizaciones." -ForegroundColor Yellow; exit 0 }

$clave = Read-Host "Inventa una contraseña para la llave (mínimo 6 caracteres, anótala)"
if ($clave.Length -lt 6) { Write-Host "La contraseña debe tener al menos 6 caracteres." -ForegroundColor Red; exit 1 }

& $keytool -genkeypair -v -keystore $llave -alias protocolo -keyalg RSA -keysize 2048 -validity 10000 `
    -storepass $clave -keypass $clave -dname "CN=Protocolo Aislamiento, O=Personal, C=MX"

# Para compilar en esta PC con la misma llave
$props = Join-Path $PSScriptRoot "..\android\keystore.properties"
@"
storeFile=$($llave -replace '\\','/')
storePassword=$clave
keyAlias=protocolo
keyPassword=$clave
"@ | Set-Content -Encoding ASCII $props

[Convert]::ToBase64String([IO.File]::ReadAllBytes($llave)) | Set-Clipboard
Write-Host ""
Write-Host "Listo. Llave: $llave  (haz una copia de respaldo en una USB)" -ForegroundColor Green
Write-Host "El texto para el secreto KEYSTORE_BASE64 ya está COPIADO en el portapapeles." -ForegroundColor Green
Write-Host "Secretos en GitHub:  KEYSTORE_BASE64 = (pegar)   KEYSTORE_PASSWORD = tu contraseña"
Write-Host "                     KEY_ALIAS = protocolo        KEY_PASSWORD = tu contraseña"
