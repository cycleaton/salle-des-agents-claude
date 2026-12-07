@echo off
rem Salle des agents Claude : lance le serveur sans fenêtre (s'il ne tourne pas déjà) et ouvre la salle.
setlocal
cd /d "%~dp0"
where pythonw >nul 2>nul && (start "" pythonw -I -X utf8 "%~dp0serveur.py" --ouvrir & goto :fin)
where pyw >nul 2>nul && (start "" pyw -3 -I -X utf8 "%~dp0serveur.py" --ouvrir & goto :fin)
where python >nul 2>nul && (start "Salle des agents" /min python -I -X utf8 "%~dp0serveur.py" --ouvrir & goto :fin)
where py >nul 2>nul && (start "Salle des agents" /min py -3 -I -X utf8 "%~dp0serveur.py" --ouvrir & goto :fin)
echo Python est introuvable. Installez Python 3.9 ou plus recent depuis https://www.python.org/downloads/
echo (cochez "Add python.exe to PATH" pendant l'installation), puis relancez ce fichier.
pause
:fin
endlocal
