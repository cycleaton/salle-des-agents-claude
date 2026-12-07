#!/bin/sh
# Salle des agents Claude : arrête le serveur lancé par lancer.sh.
DOSSIER="$(cd "$(dirname "$0")" && pwd)"
if pkill -f "$DOSSIER/serveur.py"; then echo "Salle des agents arrêtée."; else echo "La salle ne tournait pas."; fi
