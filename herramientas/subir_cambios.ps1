# Sube tus cambios a GitHub. Si subes la versión, GitHub publica la actualización y las apps la ofrecen.
# Uso (PowerShell, desde la carpeta del proyecto):   powershell -ExecutionPolicy Bypass -File herramientas\subir_cambios.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$archivo = "llenar_protocolo.py"
$texto = [IO.File]::ReadAllText((Resolve-Path $archivo))
$m = [regex]::Match($texto, '(?m)^VERSION = "(\d+)\.(\d+)"')
$actual = "$($m.Groups[1].Value).$($m.Groups[2].Value)"
$sig = "$($m.Groups[1].Value).$([int]$m.Groups[2].Value + 1)"

# ¿La versión del archivo ya está publicada en GitHub? (una entrega nueva ya trae el número subido)
git fetch --tags --quiet 2>$null
$yaPublicada = [bool](git tag --list "v$actual")
if (-not $yaPublicada) { $sig = $actual }

Write-Host "Versión en el archivo: v$actual" $(if ($yaPublicada) { "(ya publicada)" } else { "(aún no publicada)" })
$r = Read-Host "¿Publicar como actualización v$sig? (S = sí / N = solo guardar en GitHub sin actualizar) [S]"
$publicar = ($r -eq "" -or $r -match '^[sSyY]')
if ($publicar) {
    $notas = Read-Host "¿Qué cambió? (una línea; Enter = usar CAMBIOS.md tal como viene)"
    if ($sig -ne $actual) {
        $texto = $texto.Remove($m.Index, $m.Length).Insert($m.Index, "VERSION = `"$sig`"")
        [IO.File]::WriteAllText((Resolve-Path $archivo), $texto, (New-Object Text.UTF8Encoding $false))
    }
    if ($notas) { "- $notas" | Set-Content -Encoding UTF8 CAMBIOS.md }
    $mensaje = "v$sig" + $(if ($notas) { " - $notas" } else { "" })
} else {
    $mensaje = Read-Host "Descripción del cambio"
}

git add -A
git commit -m $mensaje
git push
Write-Host ""
if ($publicar) {
    Write-Host "Subido. En ~15 min GitHub publica v$sig (pestaña Actions -> verde) y las apps avisan al abrirse." -ForegroundColor Green
} else {
    Write-Host "Subido sin nueva versión." -ForegroundColor Green
}
