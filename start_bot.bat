@echo off
echo ================================================
echo   AI Trading Desk - Lancement
echo ================================================
echo.

echo [1/2] Lancement du serveur Python...
start "TRADING - Serveur Python" cmd /k "cd /d E:\claude\bot_trading_view_v1 && python main.py"

echo Attente 3 secondes...
timeout /t 3 /nobreak > nul

echo [2/2] Lancement de ngrok...
start "TRADING - ngrok tunnel" cmd /k "ngrok http 8000"

echo.
echo ================================================
echo   Les 2 fenetres sont ouvertes.
echo.
echo   Attends que ngrok affiche son URL https://
echo   puis verifie : http://localhost:8000/health
echo ================================================
echo.
pause
