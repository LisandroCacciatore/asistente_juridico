@echo off
title Parar Asistente y Portal - Estudio Segovia
chcp 65001 >nul

:: Cierra los procesos que estan escuchando en 8000 (asistente) y 8100 (portal).
:: Solo mata esos dos puertos: no toca Chrome ni otras ventanas de Python.

echo Cerrando asistente (8000) y portal (8100)...
powershell -NoProfile -Command "foreach ($p in 8000,8100) { $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue; if ($c) { foreach ($x in $c) { Stop-Process -Id $x.OwningProcess -Force -ErrorAction SilentlyContinue }; Write-Host \"  $p : cerrado\" } else { Write-Host \"  $p : ya estaba libre\" } }"

echo.
echo Listo.
timeout /t 3 >nul
