@echo off
echo ============================================
echo   Instalando dependencias Python...
echo ============================================
pip install -r requirements.txt --quiet
if "%NOTION_API_KEY%"=="" (
	echo.
	echo ============================================
	echo   NOTION_API_KEY no esta definido en esta
	echo   consola. Configuralo antes de iniciar.
	echo ============================================
)
if exist package.json (
	echo ============================================
	echo   Instalando dependencias npm...
	echo ============================================
	call npm install --silent
)
echo.
echo ============================================
echo   Iniciando Dashboard de Finanzas
echo   Abre: http://localhost:5000
echo ============================================
python notion_proxy.py
pause
