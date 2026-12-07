#!/bin/sh
# Salle des agents Claude : lance le serveur en arrière-plan (s'il ne tourne pas déjà) et ouvre la salle.
DOSSIER="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$(command -v python3 || command -v python)"
if [ -z "$PYTHON" ]; then
  echo "Python 3.9 ou plus récent est introuvable : installez-le puis relancez ce script." >&2
  exit 1
fi
nohup "$PYTHON" -I -X utf8 "$DOSSIER/serveur.py" --ouvrir "$@" >"$DOSSIER/salle.log" 2>&1 &
sleep 2
tail -n 5 "$DOSSIER/salle.log"
