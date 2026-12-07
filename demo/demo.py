"""Démonstration de la Salle des agents, avec une équipe fictive : aucun agent réel ni compte Claude nécessaire.

    python demo/demo.py              crée les données fictives et ouvre la salle sur http://127.0.0.1:8770/
    python demo/demo.py --port 8771  autre port

Les données sont créées dans demo/donnees (effacées et recréées à chaque lancement, jamais dans git).
Tant que le script tourne, les agents « au travail » enchaînent de nouvelles actions : la salle bouge en direct.
Ctrl+C pour arrêter.
"""
import argparse
import json
import os
import random
import shutil
import stat
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
DONNEES = ICI / "donnees"
PROJET = DONNEES / "boutique-en-ligne"
SESSIONS = DONNEES / "claude" / "projects" / "demo-boutique-en-ligne"
SESSION = "11111111-2222-3333-4444-555555555555"

# id, description, consigne, type, état, minutes depuis la dernière action, actions (outil, entrée)
EQUIPE = [
    ("a1f0c2d3e4b5a6970", "Interface : page panier", "Tu es le développeur interface de l'équipe.", "developpeur", "travaille", 0, [
        ("Read", {"file_path": "src/pages/Panier.tsx"}), ("Edit", {"file_path": "src/pages/Panier.tsx"}),
        ("Edit", {"file_path": "src/components/LignePanier.tsx"}), ("Bash", {"description": "Lance les tests de l'interface"})]),
    ("a2e1d0c9b8a7f6e51", "Cœur : API de paiement", "Tu es le développeur back-end de l'équipe.", "developpeur", "travaille", 0, [
        ("Read", {"file_path": "api/paiement.py"}), ("Write", {"file_path": "api/paiement.py"}),
        ("Edit", {"file_path": "api/commandes.py"}), ("Bash", {"description": "Compile et lance le serveur d'API"})]),
    ("a3b2c1d0e9f8a7b62", "Cœur : base de données des commandes", "Tu es le développeur back-end de l'équipe.", "developpeur", "travaille", 0, [
        ("Read", {"file_path": "db/schema.sql"}), ("Edit", {"file_path": "db/schema.sql"}),
        ("Write", {"file_path": "db/migrations/0004_commandes.sql"})]),
    ("a4c3b2a1f0e9d8c73", "Tests : panier et paiement", "Tu es le testeur de l'équipe.", "testeur", "réfléchit", 3, [
        ("Read", {"file_path": "tests/test_panier.py"}), ("Write", {"file_path": "tests/test_paiement.py"})]),
    ("a5d4c3b2a1f0e9d84", "Recherche : bibliothèques de paiement", "Tu es le chercheur de l'équipe.", "general-purpose", "en pause", 25, [
        ("WebSearch", {"query": "bibliothèque paiement carte open source"}), ("Write", {"file_path": "docs/comparatif_paiement.md"})]),
    ("a6e5d4c3b2a1f0e95", "Relecture : lot 1 (connexion)", "Tu es le relecteur de code de l'équipe.", "relecteur-code", "terminé", 40, [
        ("Bash", {"description": "Compare la branche avec main"}), ("Read", {"file_path": "src/pages/Connexion.tsx"})]),
    ("a7f6e5d4c3b2a1f06", "Interface : écran de connexion", "Tu es le développeur interface de l'équipe.", "developpeur", "terminé", 55, [
        ("Write", {"file_path": "src/pages/Connexion.tsx"}), ("Edit", {"file_path": "src/styles/formulaires.css"})]),
    ("a8a7f6e5d4c3b2a17", "Docs : guide d'installation", "Tu es le documentaliste de l'équipe.", "documentaliste", "terminé", 70, [
        ("Read", {"file_path": "README.md"}), ("Edit", {"file_path": "README.md"}), ("Edit", {"file_path": "CHANGELOG.md"})]),
    ("a9b8a7f6e5d4c3b28", "Exploration du code existant", "Trouve où sont gérés les prix et les remises.", "Explore", "terminé", 90, [
        ("Grep", {"pattern": "remise"}), ("Glob", {"pattern": "src/**/*.ts"})]),
    ("aab9b8a7f6e5d4c39", "Tests : écran de connexion", "Tu es le testeur de l'équipe.", "testeur", "arrêté", 200, [
        ("Write", {"file_path": "tests/test_connexion.py"})]),
]

ACTIONS_VIVANTES = [
    ("Read", "src/pages/Panier.tsx"), ("Edit", "src/pages/Panier.tsx"), ("Read", "api/paiement.py"),
    ("Edit", "api/paiement.py"), ("Edit", "db/schema.sql"), ("Grep", "total"), ("Edit", "src/components/Resume.tsx"),
    ("Bash", "Lance les tests"), ("Read", "api/commandes.py"), ("Write", "tests/test_total.py"),
]


def iso(t):
    return t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def ligne(**d):
    return json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n"


def outil(ts, nom, entree, n):
    return ligne(type="assistant", timestamp=iso(ts), message={"content": [
        {"type": "tool_use", "id": f"t{n}", "name": nom, "input": entree}]})


def resultat(ts, n):
    return ligne(type="user", timestamp=iso(ts), message={"content": [{"type": "tool_result", "tool_use_id": f"t{n}"}]})


def entree_vivante(nom, cible):
    if nom == "Grep":
        return {"pattern": cible}
    if nom == "Bash":
        return {"description": cible}
    return {"file_path": cible}


def ecrire_agent(dossier, ident, description, consigne, type_, etat, minutes, actions, maintenant):
    fin = maintenant - timedelta(minutes=minutes, seconds=random.randint(5, 40) if minutes == 0 else 0)
    debut = fin - timedelta(minutes=12 + 3 * len(actions))
    texte = ligne(type="user", timestamp=iso(debut), message={"content": consigne + " Travaille dans ta copie git, puis fais un rapport court."})
    pas = (fin - debut) / (len(actions) + 1)
    for i, (nom, entree) in enumerate(actions, 1):
        t = debut + pas * i
        texte += outil(t, nom, entree, i)
        if not (etat == "travaille" and i == len(actions)):        # la dernière action d'un agent au travail est en cours
            texte += resultat(t + timedelta(seconds=4), i)
    if etat == "terminé":
        texte += ligne(type="assistant", timestamp=iso(fin), message={"stop_reason": "end_turn", "content": [
            {"type": "text", "text": "Terminé : travail commité dans ma branche, tests verts."}]})
    elif etat in ("réfléchit", "en pause", "arrêté"):
        texte += ligne(type="assistant", timestamp=iso(fin), message={"content": [
            {"type": "text", "text": "Je compare les résultats avant de continuer."}]})
    (dossier / f"agent-{ident}.jsonl").write_text(texte, encoding="utf8")
    (dossier / f"agent-{ident}.meta.json").write_text(json.dumps(
        {"agentType": type_, "description": description, "finished": etat == "terminé"}, ensure_ascii=False), encoding="utf8")
    horodatage = fin.timestamp()
    for f in (dossier / f"agent-{ident}.jsonl", dossier / f"agent-{ident}.meta.json"):
        os.utime(f, (horodatage, horodatage))


def git(*args):
    subprocess.run(["git", "-C", str(PROJET), "-c", "user.name=Démo", "-c", "user.email=demo@example.com", *args],
                   capture_output=True, check=False)


def creer_projet():
    (PROJET / "docs" / "adr").mkdir(parents=True)
    (PROJET / "logs").mkdir()
    (PROJET / "CHANGELOG.md").write_text("""# Journal des changements

## [Non publié]
### Ajouté
- Page panier : modifier les quantités sans recharger la page
- API de paiement par carte (mode test)
### Corrigé
- Le total ne comptait pas les frais de livraison

## [1.1.0] — 2026-11-28 — Écran de connexion (déployée)
- Connexion par adresse e-mail
- Mot de passe oublié
- Messages d'erreur plus clairs

## [1.0.0] — 2026-11-10 — Première version
- Catalogue des produits
- Fiche produit
""", encoding="utf8")
    (PROJET / "ROADMAP.md").write_text("""# Feuille de route

## Version 1.2
- [x] Écran de connexion
- [~] Page panier
- [~] API de paiement
- [ ] Récapitulatif de commande
- [ ] E-mail de confirmation

## Version 1.3
- [ ] Codes promo
- [ ] Suivi de livraison
""", encoding="utf8")
    (PROJET / "docs" / "adr" / "0001-paiement-en-mode-test.md").write_text(
        "# 1. Paiement en mode test d'abord\n\nStatut : accepté\n", encoding="utf8")
    (PROJET / "docs" / "adr" / "0002-base-de-donnees.md").write_text(
        "# 2. Une seule base de données pour les commandes\n\nStatut : proposé\n", encoding="utf8")
    (PROJET / "VERSION.txt").write_text("Boutique en ligne — version 1.1.0\nDéployée le 28/11/2026\n", encoding="utf8")
    (PROJET / "logs" / "controle.log").write_text("""==> Installation des dépendances
OK dépendances à jour
==> Compilation
OK 0 erreur, 0 avertissement
==> Tests unitaires
OK 214 tests réussis
==> Tests de bout en bout
KO 1 test en échec : paiement refusé non affiché
Bilan : 3 OK, 1 KO
FIN
""", encoding="utf8")
    git("init", "-q", "-b", "main")
    for message, fichier in [("Catalogue des produits", "CHANGELOG.md"), ("Écran de connexion", "ROADMAP.md"),
                             ("Version 1.1.0", "VERSION.txt"), ("Décisions : paiement et base de données", "docs"),
                             ("Page panier : quantités modifiables", "logs")]:
        git("add", fichier)
        git("commit", "-q", "-m", message)


def creer_donnees():
    if DONNEES.exists():
        def lecture_seule(fonction, chemin, _erreur):      # git range ses objets en lecture seule sous Windows
            os.chmod(chemin, stat.S_IWRITE)
            fonction(chemin)
        shutil.rmtree(DONNEES, onerror=lecture_seule)
    maintenant = datetime.now(timezone.utc)
    sous_agents = SESSIONS / SESSION / "subagents"
    sous_agents.mkdir(parents=True)
    for agent in EQUIPE:
        ecrire_agent(sous_agents, *agent, maintenant)
    principal = ligne(type="user", timestamp=iso(maintenant - timedelta(hours=2)), message={"content": "Fais avancer la version 1.2."})
    for i, (nom, entree) in enumerate([("Agent", {"description": "Interface : page panier"}),
                                       ("Agent", {"description": "Cœur : API de paiement"}),
                                       ("Agent", {"description": "Tests : panier et paiement"})], 1):
        t = maintenant - timedelta(minutes=10 - i)
        principal += outil(t, nom, entree, i) + resultat(t + timedelta(seconds=2), i)
    (SESSIONS / f"{SESSION}.jsonl").write_text(principal, encoding="utf8")
    creer_projet()
    (DONNEES / "chat.json").write_text(json.dumps({"conversation": "demo", "session": None, "messages": [
        {"n": 1, "qui": "vous", "texte": "Où en est la page panier ?", "h": int(time.time()) - 300},
        {"n": 2, "qui": "claude", "texte": "Elle avance bien : les quantités se modifient sans recharger la page. "
                                          "Il reste le total avec la livraison, puis les tests. Je te préviens dès que "
                                          "c'est prêt à essayer.", "h": int(time.time()) - 290},
    ]}, ensure_ascii=False, indent=1), encoding="utf8")
    config = {
        "titre": "Salle des agents",
        "sous_titre": "Boutique en ligne (démo) — l'équipe Claude en direct",
        "claude": {"dossier": str(DONNEES / "claude")},
        "projet": {"dossier": str(PROJET), "feuille_de_route": "ROADMAP.md", "fichier_version": "VERSION.txt"},
        "machines": {"processus": [{"nom": "Serveur de démo", "exe": Path(sys.executable).name,
                                    "aide": "Le serveur Python qui fait tourner cette démo."}],
                     "journaux_controle": {"dossier": "logs", "motif": "*.log"}},
        "chat": {"fichier": str(DONNEES / "chat.json"), "dossier": str(PROJET)},
    }
    (DONNEES / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=1), encoding="utf8")


def faire_vivre():
    """Ajoute une action aux agents au travail toutes les quelques secondes."""
    au_travail = [a for a in EQUIPE if a[4] == "travaille"]
    n = 100
    while True:
        time.sleep(random.uniform(3, 6))
        ident = random.choice(au_travail)[0]
        chemin = SESSIONS / SESSION / "subagents" / f"agent-{ident}.jsonl"
        n += 1
        nom, cible = random.choice(ACTIONS_VIVANTES)
        maintenant = datetime.now(timezone.utc)
        with open(chemin, "a", encoding="utf8") as f:
            f.write(resultat(maintenant, n - 1) + outil(maintenant, nom, entree_vivante(nom, cible), n))


def main():
    parseur = argparse.ArgumentParser(description="Démonstration de la Salle des agents (équipe fictive).")
    parseur.add_argument("--port", type=int, default=8770)
    parseur.add_argument("--sans-navigateur", action="store_true", help="n'ouvre pas le navigateur")
    a = parseur.parse_args()
    creer_donnees()
    env = dict(os.environ, SALLE_CONFIG=str(DONNEES / "config.json"))
    commande = [sys.executable, "-X", "utf8", str(RACINE / "serveur.py"), "--port", str(a.port)]
    if not a.sans_navigateur:
        commande.append("--ouvrir")
    serveur = subprocess.Popen(commande, env=env)
    print(f"Démo : http://127.0.0.1:{a.port}/  (Ctrl+C pour arrêter)")
    try:
        faire_vivre()
    except KeyboardInterrupt:
        pass
    finally:
        serveur.terminate()


if __name__ == "__main__":
    main()
