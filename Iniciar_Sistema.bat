@echo off
echo Iniciando Sistema SOLTECMA...
:: Abre el navegador en la dirección del sistema
start http://127.0.0.1:5000
:: Ejecuta el servidor de Python
python app.py
pause