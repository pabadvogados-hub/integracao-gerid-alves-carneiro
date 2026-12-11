@echo off
chcp 65001 >nul
title Instalacao - Robo GERID
cd /d "%~dp0"

echo ============================================
echo  Instalacao do robo GERID
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
  where py >nul 2>nul
  if errorlevel 1 (
    echo [ERRO] Python nao encontrado.
    echo        Instale o Python 3.10 ou mais novo em python.org,
    echo        marcando a opcao "Add python.exe to PATH", e rode este arquivo de novo.
    pause
    exit /b 1
  )
  set PY=py
) else (
  set PY=python
)

echo [1/3] Instalando as dependencias...
%PY% -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo [ERRO] Falha ao instalar as dependencias. Veja a mensagem acima.
  pause
  exit /b 1
)

echo.
echo [2/3] Preparando o arquivo .env...
if not exist ".env" (
  copy /y ".env.example" ".env" >nul
  echo        .env criado a partir do .env.example.
  echo        ABRA o .env no Bloco de Notas e preencha GERID_URL, PASTA_CLIENTES e,
  echo        se houver, SISTEMA_URL e SISTEMA_TOKEN.
) else (
  echo        .env ja existe e foi mantido como esta.
)

echo.
echo [3/3] Conferindo a instalacao (verificar.py)...
%PY% verificar.py

echo.
echo Fim da instalacao. Se aparecer PENDENCIAS, siga as orientacoes acima
echo e os passos do INSTALAR.md. Para conferir de novo: python verificar.py
pause
