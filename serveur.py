"""Salle des agents Claude : voir en direct ce que font Claude Code et ses sous-agents, et parler à Claude.

Serveur local, bibliothèque standard de Python seulement (Python 3.9 ou plus récent, rien à installer).

Lancement : python serveur.py [--ouvrir] [--port 8765]   puis ouvrir http://127.0.0.1:8765/
Routes : « / » = les salles animées, « /api/etat » = données JSON (« ?heures=24 » : agents actifs depuis N heures,
         0 = tous), « /apercu/<id>.png » = images déclarées dans organisation.json, « /api/chat » = chat avec Claude.

Réglages (tous facultatifs) :
- config.json        : projet suivi, programmes surveillés, chat… (modèle commenté : config.exemple.json)
- organisation.json  : direction, chef de projet, pôles, règles de rangement des agents, salles
                       (sans ce fichier, organisation.exemple.json est utilisée)
- agents.json        : forcer le rôle, la couleur ou la tâche d'un agent, ou le masquer (modèle : agents.exemple.json)

Les agents sont découverts tout seuls dans les journaux de Claude Code (~/.claude/projects/<projet>/<session>/subagents).
Les salles sont en lecture seule. Le chat, lui, lance Claude Code (« claude -p ») pour répondre : il est réservé
par défaut à ce PC.
"""
import colorsys
import csv
import hashlib
import io
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import unicodedata
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ICI = Path(__file__).resolve().parent
VERSION = "1.0.0"
WINDOWS = os.name == "nt"


# ---------------------------------------------------------------------------
# Réglages : config.json (facultatif) par-dessus les valeurs par défaut ci-dessous.
# ---------------------------------------------------------------------------
CONFIG_DEFAUT = {
    "titre": "Salle des agents",
    "sous_titre": "Claude Code et ses agents, en direct",
    "hote": "127.0.0.1",            # 0.0.0.0 pour voir la salle depuis un autre appareil (le chat reste protégé)
    "port": 8765,
    "claude": {
        "dossier": "",               # dossier de Claude Code ; vide = CLAUDE_CONFIG_DIR ou ~/.claude
        "projets": [],               # dossiers de projet suivis ; vide = tous les projets
    },
    "projet": {
        "dossier": "",               # dépôt git du projet (commits, CHANGELOG, décisions) ; vide = rien
        "branche": "",               # branche principale ; vide = main ou master
        "changelog": "CHANGELOG.md",
        "decisions": "docs/adr",
        "feuille_de_route": "",      # fichier Markdown avec des cases « - [ ] » / « - [x] »
        "fichier_version": "",       # fichier texte dont les 2 premières lignes décrivent la version en service
        "dossier_copies": "",        # dossier des copies de travail (git worktree) des agents
    },
    "machines": {
        "processus": [],             # [{"nom": "Unity", "exe": "Unity.exe", "aide": "…"}]
        "journaux_controle": {"dossier": "", "motif": "*.log"},
        "durees_csv": "",
    },
    "chat": {
        "actif": True,
        "fichier": "chat.json",      # conversation enregistrée (relatif = dans le dossier de la salle)
        "dossier": "",               # dossier où Claude travaille ; vide = projet.dossier, sinon le dossier personnel
        "claude": "",                # chemin de l'exécutable claude ; vide = cherché tout seul
        "mode_autorisations": "acceptEdits",
        "modele": "",
        "consigne": "",              # consigne ajoutée à la consigne par défaut du chat
        "reseaux_autorises": ["127.0.0.0/8", "::1/128"],
        "noms_hote": [],             # noms d'hôte acceptés en plus de localhost et du nom du PC
    },
}


def fusionner(defaut, ajout):
    if not isinstance(ajout, dict):
        return defaut
    resultat = dict(defaut)
    for cle, valeur in ajout.items():
        if cle.startswith("_"):
            continue
        resultat[cle] = fusionner(defaut[cle], valeur) if isinstance(defaut.get(cle), dict) else valeur
    return resultat


def charger_config(chemin=None):
    chemin = Path(chemin) if chemin else ICI / "config.json"
    try:
        return fusionner(CONFIG_DEFAUT, json.loads(chemin.read_text(encoding="utf-8-sig"))), None
    except FileNotFoundError:
        return fusionner(CONFIG_DEFAUT, {}), None
    except (OSError, ValueError) as erreur:
        return fusionner(CONFIG_DEFAUT, {}), f"config.json illisible ({erreur}) : réglages par défaut utilisés."


CONFIG, ERREUR_CONFIG = charger_config(os.environ.get("SALLE_CONFIG"))


def chemin_projet(valeur):
    """Chemin d'un réglage du projet : absolu tel quel, relatif = dans le dossier du projet. None si non réglé."""
    if not valeur:
        return None
    p = Path(os.path.expandvars(os.path.expanduser(str(valeur))))
    if p.is_absolute():
        return p
    racine = CONFIG["projet"]["dossier"]
    return Path(os.path.expanduser(racine)) / p if racine else None


PROJET = os.path.expanduser(CONFIG["projet"]["dossier"]) if CONFIG["projet"]["dossier"] else ""
CHANGELOG = chemin_projet(CONFIG["projet"]["changelog"])
ADR = chemin_projet(CONFIG["projet"]["decisions"])
FEUILLE = chemin_projet(CONFIG["projet"]["feuille_de_route"])
VERSION_FICHIER = chemin_projet(CONFIG["projet"]["fichier_version"])
LOGS = chemin_projet((CONFIG["machines"]["journaux_controle"] or {}).get("dossier"))
LOGS_MOTIF = (CONFIG["machines"]["journaux_controle"] or {}).get("motif") or "*.log"
DUREES = chemin_projet(CONFIG["machines"]["durees_csv"])
DOSSIER_COPIES = chemin_projet(CONFIG["projet"]["dossier_copies"])


def dossier_claude():
    reglage = CONFIG["claude"]["dossier"] or os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"
    return Path(os.path.expandvars(os.path.expanduser(reglage)))


def nom_dossier_projet(chemin):
    """Claude Code range les journaux d'un projet dans un dossier dont le nom est le chemin, signes remplacés par « - »."""
    return re.sub(r"[^A-Za-z0-9-]", "-", str(chemin))


def dossiers_journaux():
    """Dossiers de ~/.claude/projects à surveiller : ceux des projets réglés, sinon tous."""
    racine = dossier_claude() / "projects"
    voulus = CONFIG["claude"]["projets"] or []
    if isinstance(voulus, str):
        voulus = [voulus]
    if not voulus:
        try:
            return [d for d in racine.iterdir() if d.is_dir()]
        except OSError:
            return []
    dossiers = []
    for v in voulus:
        for nom in (str(v), nom_dossier_projet(os.path.expanduser(str(v)))):
            if (racine / nom).is_dir():
                dossiers.append(racine / nom)
                break
    return dossiers


DEPART_FIN_CHEF = 3 * 1024 * 1024   # journal de la session principale : au premier passage, seulement les 3 derniers Mo
ACTIONS_MAX = 5          # actions récentes renvoyées par agent
TEXTE_MAX = 140          # longueur maximale d'un texte affiché
TRAVAILLE_S = 90         # moins de 90 s depuis la dernière action : « travaille »
PAUSE_S = 600            # plus de 10 min sans action : « en pause »
ARRET_S = 2 * 3600       # plus de 2 h sans action et jamais fini : « arrêté » (agent interrompu, rangé aux archives)
HEURES_DEFAUT = 24       # fenêtre d'affichage par défaut
AGENTS_MAX = 300         # « depuis le début » : seulement les 300 agents les plus récents
CACHE_GIT_S = 30         # git d'un agent au travail : relu toutes les 30 s
CACHE_GIT_FINI_S = 3600  # git d'un agent terminé : ne bouge plus, relu toutes les heures
CACHE_LISTE_S = 10       # liste des fichiers de journaux : relue toutes les 10 s
RAFRAICHIR_S = 3         # l'état est recalculé en tâche de fond toutes les 3 s
CACHE_ETAT_S = 10        # autre période que celle par défaut : calcul partagé 10 s
SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# ---------------------------------------------------------------------------
# Masquage : aucun secret, aucune clé, aucun chemin de clé ne doit arriver dans la page.
# ---------------------------------------------------------------------------
SECRET_PREFIXE = re.compile(r"(?i)\b(?:sk|pk|rk|xi|ghp|gho|github_pat|glpat|xox[abp])[-_][A-Za-z0-9_\-]{12,}")
SECRET_ASSIGNE = re.compile(r"(?i)((?:api[_-]?key|apikey|token|secret|password|mot[_ ]de[_ ]passe|passwd|bearer|"
                            r"authorization|xi-api-key)[\"']?\s*[:=]?\s*[\"']?)[^\s\"',;]{6,}")
SECRET_OPAQUE = re.compile(r"\b[A-Za-z0-9_\-+]{40,}={0,2}|\b[a-f0-9]{32,}\b")   # jetons, longues empreintes
CHEMIN = re.compile(r"[A-Za-z]:[\\/][^\s\"'|<>]*")
FICHIER_SENSIBLE = re.compile(r"(?i)(\.env\b|secret|credential|token|api[_-]?key|\bcl[eé]s?\b|\.pem\b|\.key\b|\.pfx\b|"
                              r"id_rsa|password|motdepasse)")


def masquer(texte):
    texte = SECRET_PREFIXE.sub("•••", str(texte))
    texte = SECRET_ASSIGNE.sub(r"\1•••", texte)
    texte = SECRET_OPAQUE.sub("•••", texte)
    return CHEMIN.sub(lambda m: "[fichier protégé]" if FICHIER_SENSIBLE.search(m.group(0)) else m.group(0), texte)


def court(texte, maxi=TEXTE_MAX):
    texte = " ".join(masquer(texte).split())
    return texte if len(texte) <= maxi else texte[:maxi - 1] + "…"


def nom_fichier(chemin):
    if FICHIER_SENSIBLE.search(str(chemin)):
        return "fichier protégé"
    return Path(str(chemin).replace("\\", "/")).name


def decrire(outil, entree):
    """Traduit un appel d'outil en phrase courte compréhensible par la direction."""
    chemin = entree.get("file_path") or entree.get("notebook_path")
    if outil in ("Read", "Edit", "Write", "NotebookEdit") and chemin:
        verbe = {"Read": "Lit", "Edit": "Modifie", "Write": "Écrit", "NotebookEdit": "Modifie"}[outil]
        return f"{verbe} {nom_fichier(chemin)}"
    if outil == "Grep":
        return f"Cherche « {entree.get('pattern', '')} »"
    if outil == "Glob":
        return f"Liste les fichiers {entree.get('pattern', '')}"
    if outil == "WebSearch":
        return f"Recherche sur le web : {entree.get('query', '')}"
    if outil == "WebFetch":
        return "Consulte une page web"
    if outil == "SubagentHandback":
        return "Remet son rapport final"
    if outil == "Agent":
        return f"Confie une tâche : {entree.get('description', '')}"
    if outil == "Skill":
        return f"Suit la procédure {entree.get('skill', '')}"
    if outil == "ToolSearch":
        return "Prépare ses outils"
    if outil in ("TaskStop", "KillShell"):
        return "Arrête une tâche de fond"
    if outil == "Monitor":
        return "Surveille une tâche en cours"
    if entree.get("description"):
        return str(entree["description"])
    if outil in ("Bash", "PowerShell") and str(entree.get("command") or "").strip():
        # on saute les « cd … && » du début pour nommer le vrai programme lancé
        morceaux = [m.strip() for m in re.split(r"&&|;|\n", str(entree["command"])) if m.strip()]
        utiles = [m for m in morceaux if not re.match(r"(?i)(cd|set-location|pushd)\b", m)] or morceaux
        m = re.match(r"""[&.\s]*(?:"([^"]+)"|'([^']+)'|(\S+))""", utiles[0])
        premier = next((g for g in m.groups() if g), "") if m else ""
        return f"Lance une commande ({nom_fichier(premier)})"
    if outil.startswith("mcp__"):
        return "Utilise un service : " + outil.split("__")[-1].replace("_", " ")
    return outil


# ---------------------------------------------------------------------------
# Lecture incrémentale des journaux : on ne relit que les lignes ajoutées depuis le dernier passage.
# ---------------------------------------------------------------------------
class Journal:
    def __init__(self, agent_id, chemin, depart_fin=0):
        self.id = agent_id
        self.chemin = Path(chemin)
        self.depart_fin = depart_fin   # > 0 : premier passage à partir de la fin du fichier (journal énorme)
        self.verrou = threading.Lock()
        self._zero()

    def _zero(self):
        self.position = 0
        self.debut = None          # premier horodatage
        self.dernier = None        # dernier horodatage d'une action de l'agent ou d'un résultat d'outil
        # consigne de départ (jamais renvoyée telle quelle) ; lu depuis la fin, le début n'est pas une consigne
        self.prompt = "" if self.depart_fin else None
        self.outils = 0
        self.actions = []          # dernières actions, de la plus ancienne à la plus récente
        self.fichiers = []         # fichiers écrits ou modifiés (noms)
        self.pensee = ""           # dernier texte écrit par l'agent
        self.fini = False
        self.en_attente = {}       # outils lancés dont le résultat n'est pas encore revenu : id -> action

    def mettre_a_jour(self):
        with self.verrou:
            try:
                taille = self.chemin.stat().st_size
            except OSError:
                return
            if taille < self.position:      # fichier recréé : on repart de zéro
                self._zero()
            if taille == self.position:
                return
            with open(self.chemin, "rb") as f:
                if self.position == 0 and self.depart_fin and taille > self.depart_fin:
                    f.seek(taille - self.depart_fin)
                    f.readline()                # saute la ligne coupée
                    self.position = f.tell()
                f.seek(self.position)
                bloc = f.read()
            fin = bloc.rfind(b"\n")
            if fin < 0:
                return                      # ligne encore en cours d'écriture
            self.position += fin + 1
            for brute in bloc[:fin].split(b"\n"):
                self._ligne(brute)

    def _ligne(self, brute):
        # Tri rapide : seules les lignes « user » et « assistant » comptent (les autres sont volumineuses).
        if b'"type":"assistant"' not in brute and b'"type":"user"' not in brute:
            return
        try:
            d = json.loads(brute.decode("utf8", errors="replace"))
        except ValueError:
            return
        type_ = d.get("type")
        ts = d.get("timestamp")
        if ts and not self.debut:
            self.debut = ts
        msg = d.get("message") or {}
        contenu = msg.get("content")
        if type_ == "user":
            if self.prompt is None:
                if isinstance(contenu, str):
                    self.prompt = contenu
                elif isinstance(contenu, list):
                    self.prompt = " ".join(b.get("text", "") for b in contenu
                                           if isinstance(b, dict) and b.get("type") == "text")
            elif isinstance(contenu, list):
                for b in contenu:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        self.en_attente.pop(b.get("tool_use_id"), None)
                if ts:
                    self.dernier = ts
            return
        if type_ != "assistant" or not isinstance(contenu, list):
            return
        if ts:
            self.dernier = ts
        a_outil = remis = False
        for b in contenu:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                a_outil = True
                nom = b.get("name") or "?"
                entree = b.get("input") or {}
                self.outils += 1
                action = {"t": ts, "outil": nom, "texte": court(decrire(nom, entree))}
                self.actions = (self.actions + [action])[-ACTIONS_MAX:]
                self.en_attente[b.get("id")] = action
                chemin = entree.get("file_path") or entree.get("notebook_path")
                if nom in ("Edit", "Write", "NotebookEdit") and chemin:
                    nf = nom_fichier(chemin)
                    if nf in self.fichiers:
                        self.fichiers.remove(nf)
                    self.fichiers.append(nf)
                if nom == "SubagentHandback":
                    remis = True
                    self.pensee = court(entree.get("message") or "Rapport remis.", 400)
            elif b.get("type") == "text" and (b.get("text") or "").strip():
                self.pensee = court(b["text"], 400)
        # Terminé : rapport remis, ou dernier message sans outil avec stop_reason end_turn.
        self.fini = remis or (not a_outil and msg.get("stop_reason") == "end_turn")
        if self.fini:
            self.en_attente.clear()


JOURNAUX_EN_CACHE = {}


def journal(agent_id, chemin, depart_fin=0):
    cle = str(chemin)
    j = JOURNAUX_EN_CACHE.get(cle)
    if j is None:
        j = JOURNAUX_EN_CACHE[cle] = Journal(agent_id, chemin, depart_fin)
    j.mettre_a_jour()
    return j


def fichiers_agents():
    """Journaux des sous-agents de toutes les sessions suivies : [(id, journal .jsonl, meta .json, dernière activité)]."""
    def calcul():
        trouves = []
        for dossier in dossiers_journaux():
            for jsonl in dossier.glob("*/subagents/agent-*.jsonl"):
                meta = jsonl.with_name(jsonl.name[:-len(".jsonl")] + ".meta.json")
                try:
                    activite = max(jsonl.stat().st_mtime, meta.stat().st_mtime if meta.exists() else 0)
                except OSError:
                    continue
                trouves.append((jsonl.name[len("agent-"):-len(".jsonl")], jsonl, meta, activite))
        trouves.sort(key=lambda x: -x[3])
        return trouves
    return en_cache("fichiers_agents", CACHE_LISTE_S, calcul)


def session_principale():
    """Journal de la session principale la plus récente (le « chef de projet ») ou None."""
    def calcul():
        meilleur = None
        for dossier in dossiers_journaux():
            for f in dossier.glob("*.jsonl"):
                try:
                    m = f.stat().st_mtime
                except OSError:
                    continue
                if meilleur is None or m > meilleur[0]:
                    meilleur = (m, f)
        return meilleur[1] if meilleur else None
    return en_cache("session_principale", CACHE_LISTE_S, calcul)


# ---------------------------------------------------------------------------
# Déductions à partir de la consigne : rôle et copie git.
# ---------------------------------------------------------------------------
# « Tu es le relecteur de code… » ou « You are the code reviewer… » au début de la consigne d'un agent.
MOTIF_ROLE = re.compile(r"(?:Tu es|You are)\s+(?:l'|l’|le |la |les |un |une |an |a |the )?(.{3,80}?)"
                        r"(?=\s+(?:(?:pour|sur|dans|chargée?|qui|du|des|for|on|in|of|who|that)\s"
                        r"|de\s+(?:l['’]|la\s|ce\s|cette\s|mon\s|ma\s|notre\s|votre\s|ton\s|ta\s))|[«.,:;(\n]|$)",
                        re.IGNORECASE)
MOTIF_FICHE_ROLE = re.compile(r"\.claude[\\/]+agents[\\/]+([A-Za-z0-9_\-]+)\.md")
MOTIF_CHEMIN = re.compile(r"(?:[A-Za-z]:[\\/]|(?<![\w.])/)[^\s\"'`<>|*?,;()«»]+")
# Types d'agents de Claude Code -> nom affiché. organisation.json peut en ajouter (clé « noms_roles »).
ROLES_CONNUS = {
    "Explore": "Explorateur de code", "Plan": "Architecte", "web-fetch": "Lecteur de pages web",
    "statusline-setup": "Réglage de la barre d'état", "claude-code-guide": "Guide de Claude Code",
    "relecteur-code": "Relecteur de code", "developpeur": "Développeur", "testeur": "Testeur",
    "documentaliste": "Documentaliste", "chercheur": "Chercheur",
}


def joli_role(role):
    noms = charger_organisation().get("noms_roles") or {}
    nom = noms.get(role) or ROLES_CONNUS.get(role)
    if nom:
        return nom
    if re.fullmatch(r"[a-z0-9]+(?:[-_][a-z0-9]+)+", role or ""):     # type d'agent « artiste-technique »
        role = role.replace("_", " ").replace("-", " ")
        return role[0].upper() + role[1:]
    return role


def role_depuis(prompt, type_agent, description=""):
    if prompt:
        m = MOTIF_ROLE.search(prompt[:600])
        if m:
            role = m.group(1).strip(" «»\"'")
            if role:
                return role[0].upper() + role[1:]
        m = MOTIF_FICHE_ROLE.search(prompt[:800])
        if m:
            return joli_role(m.group(1))
    if type_agent and type_agent not in ("general-purpose", "fork", "claude"):
        return joli_role(type_agent)
    # « Relecture : … » -> rôle donné par organisation.json, clé « prefixes_roles » : {"relecture": "Relecteur de code"}
    premier = normaliser((description or "").split(":")[0].split()[0]) if (description or "").strip() else ""
    for prefixe, role in (charger_organisation().get("prefixes_roles") or {}).items():
        if premier.startswith(normaliser(prefixe)):
            return str(role)
    return "Agent polyvalent"


def est_depot(chemin):
    return en_cache(("depot", chemin), 300, lambda: Path(chemin, ".git").exists())


def copie_depuis(prompt):
    """Copie de travail git citée dans la consigne de l'agent (de préférence dans projet.dossier_copies)."""
    if not prompt:
        return None
    principal = os.path.normcase(os.path.normpath(PROJET)) if PROJET else None
    for m in list(MOTIF_CHEMIN.finditer(prompt[:4000]))[:40]:
        chemin = m.group(0).rstrip(".\\/:")
        if DOSSIER_COPIES:
            try:
                relatif = Path(chemin).relative_to(DOSSIER_COPIES)
            except ValueError:
                continue
            if not relatif.parts or relatif.parts[0].startswith("_"):
                continue
            chemin = str(DOSSIER_COPIES / relatif.parts[0])
        if principal and os.path.normcase(os.path.normpath(chemin)) == principal:
            continue
        if est_depot(chemin):
            return chemin.replace("\\", "/")
    return None


def couleur_depuis(agent_id):
    """Couleur stable dérivée de l'identifiant de l'agent."""
    h = int(hashlib.md5(agent_id.encode()).hexdigest()[:8], 16)
    r, g, b = colorsys.hls_to_rgb((h % 360) / 360, 0.62, 0.68)
    return "#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255))


# ---------------------------------------------------------------------------
# Git, programmes surveillés
# ---------------------------------------------------------------------------
CACHE = {}
VERROU_CACHE = threading.Lock()


def en_cache(cle, duree, calcul):
    maintenant = time.monotonic()
    v = CACHE.get(cle)
    if v and maintenant - v[0] < duree:
        return v[1]
    resultat = calcul()
    with VERROU_CACHE:
        CACHE[cle] = (maintenant, resultat)
    return resultat


def git(copie, *args):
    try:
        r = subprocess.run(["git", "-C", copie, *args], capture_output=True, text=True, encoding="utf8", errors="replace",
                           timeout=10, creationflags=SANS_FENETRE)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def branche_principale(depot):
    """Branche principale : réglage projet.branche, sinon main, sinon master, sinon la branche en cours."""
    def calcul():
        voulue = CONFIG["projet"]["branche"]
        for b in ([voulue] if voulue else []) + ["main", "master"]:
            if git(depot, "rev-parse", "--verify", "--quiet", b):
                return b
        return "HEAD"
    return en_cache(("principale", depot), 300, calcul)


def etat_git(copie, fini=False):
    """Branche, commits faits depuis la création de la branche, nombre de fichiers non commités."""
    if not copie or not Path(copie).exists():
        return None

    def calcul():
        branche = git(copie, "branch", "--show-current")
        depart = ""
        if branche:
            reflog = git(copie, "reflog", "show", "--format=%H %gs", branche).splitlines()
            if reflog and "Created from" in reflog[-1]:
                depart = reflog[-1].split()[0]
        commits = git(copie, "log", "--format=%h %s", f"{depart}..HEAD" if depart else f"{branche_principale(copie)}..HEAD", "-30")
        modifs = "" if fini else git(copie, "status", "--porcelain", "--untracked-files=no")
        return {"branche": branche, "commits": [court(c, 120) for c in commits.splitlines() if c],
                "modifies": len([m for m in modifs.splitlines() if m])}

    return en_cache(("git", copie, fini), CACHE_GIT_FINI_S if fini else CACHE_GIT_S, calcul)


def programmes_lances():
    """Noms (en minuscules) des programmes qui tournent sur ce PC."""
    def calcul():
        try:
            if WINDOWS:
                r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, encoding="oem",
                                   errors="replace", timeout=10, creationflags=SANS_FENETRE)
                return {l.split('","')[0].strip('"').lower() for l in (r.stdout or "").splitlines() if l.startswith('"')}
            r = subprocess.run(["ps", "-A", "-o", "comm="], capture_output=True, text=True, errors="replace", timeout=10)
            return {Path(l.strip()).name.lower() for l in (r.stdout or "").splitlines() if l.strip()}
        except (OSError, subprocess.SubprocessError):
            return set()
    return en_cache("programmes", 5, calcul)


def processus_surveilles():
    """Programmes déclarés dans config.json (machines.processus) et s'ils tournent."""
    liste = [p for p in CONFIG["machines"]["processus"] or [] if isinstance(p, dict) and p.get("exe")]
    if not liste:
        return []
    lances = programmes_lances()
    return [{"nom": court(p.get("nom") or p["exe"], 40), "exe": court(p["exe"], 60), "aide": court(p.get("aide") or "", 200),
             "actif": str(p["exe"]).lower() in lances} for p in liste]


def commits_projet():
    if not PROJET:
        return []
    return en_cache("projet", CACHE_GIT_S,
                    lambda: [court(c, 120) for c in git(PROJET, "log", "--format=%h %s", "-6").splitlines() if c])


# ---------------------------------------------------------------------------
# État complet
# ---------------------------------------------------------------------------
def reglages_manuels():
    """agents.json (facultatif) : réglages forcés par id (role, couleur, tache, copie, masquer)."""
    try:
        config = json.loads((ICI / "agents.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    liste = config.get("agents", [])
    if isinstance(liste, dict):
        return liste
    return {a["id"]: a for a in liste if isinstance(a, dict) and a.get("id")}


def iso_vers_dt(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00")) if ts else None


def statut_de(j, meta_fini, maintenant):
    if j.fini or meta_fini:
        return "terminé"
    dernier = iso_vers_dt(j.dernier or j.debut)
    if not dernier:
        return "réfléchit"
    ecart = (maintenant - dernier).total_seconds()
    if ecart < TRAVAILLE_S:
        return "travaille"
    if ecart < PAUSE_S:
        # une commande longue (compilation, tests) dont on attend le résultat compte comme du travail
        return "travaille" if j.en_attente else "réfléchit"
    return "en pause" if ecart < ARRET_S else "arrêté"


def fiche_agent(agent_id, jsonl, meta_chemin, reglages, maintenant):
    try:
        meta = json.loads(meta_chemin.read_text(encoding="utf8"))
    except (OSError, ValueError):
        meta = {}
    r = reglages.get(agent_id, {})
    if r.get("masquer"):
        return None
    j = journal(agent_id, jsonl)
    statut = statut_de(j, bool(meta.get("finished")), maintenant)
    debut, dernier = iso_vers_dt(j.debut), iso_vers_dt(j.dernier)
    fin = dernier if statut == "terminé" and dernier else maintenant
    copie = (r.get("copie") or copie_depuis(j.prompt) or "").replace("\\", "/") or None
    description = r.get("tache") or meta.get("description") or "Tâche sans nom"
    actions = j.actions[::-1]
    en_cours = list(j.en_attente.values())
    if statut == "terminé":
        derniere = "Travail terminé, rapport remis."
    elif statut == "arrêté":
        derniere = "Interrompu sans rapport final."
    elif en_cours and statut == "travaille":
        derniere = en_cours[-1]["texte"]
    elif actions:
        derniere = actions[0]["texte"]
    else:
        derniere = "S'installe et lit les consignes…"
    return {
        "id": agent_id,
        "description": court(description, 90),
        "role": court(joli_role(r.get("role") or "") or role_depuis(j.prompt, meta.get("agentType"), description), 48),
        "couleur": r.get("couleur") or couleur_depuis(agent_id),
        "statut": statut,
        "debut": j.debut,
        "dernier": j.dernier,
        "duree_s": max(0, int((fin - debut).total_seconds())) if debut else 0,
        "inactif_s": max(0, int((maintenant - dernier).total_seconds())) if dernier else None,
        "outils": j.outils,
        "derniere_action": derniere,
        "actions": actions,
        "fichiers": list(reversed(j.fichiers)),
        "pensee": j.pensee,
        "copie": copie,
        "git": etat_git(copie, statut in ("terminé", "arrêté")),
    }


VERROU_ETAT = threading.Lock()


DERNIER_ETAT = {}           # dernier état calculé pour la période par défaut (servi tout de suite aux pages)


def etat_complet(heures=HEURES_DEFAUT):
    if heures == HEURES_DEFAUT and DERNIER_ETAT:
        return DERNIER_ETAT["etat"]
    with VERROU_ETAT:
        return en_cache(("etat", heures), CACHE_ETAT_S, lambda: _calcul_etat(heures))


def rafraichir_en_boucle():
    """Recalcule l'état en continu : les requêtes ne lisent jamais les journaux ni git elles-mêmes."""
    while True:
        try:
            DERNIER_ETAT["etat"] = _calcul_etat(HEURES_DEFAUT)
        except Exception as erreur:          # une erreur passagère (fichier en cours d'écriture) ne doit pas tuer la boucle
            print("Calcul de l'état impossible :", erreur)
        time.sleep(RAFRAICHIR_S)


def _calcul_etat(heures):
    maintenant = datetime.now(timezone.utc)
    limite = time.time() - heures * 3600 if heures > 0 else 0
    reglages = reglages_manuels()
    agents, hors_fenetre = [], 0
    vus = set()
    for agent_id, jsonl, meta_chemin, activite in fichiers_agents():      # du plus récent au plus ancien
        if activite < limite or len(agents) >= AGENTS_MAX:
            hors_fenetre += 1
            continue
        if agent_id in vus:              # même agent repris dans une session copiée : on garde le plus récent
            continue
        vus.add(agent_id)
        fiche = fiche_agent(agent_id, jsonl, meta_chemin, reglages, maintenant)
        if fiche:
            agents.append(fiche)
    agents.sort(key=lambda a: a["debut"] or "")
    organisation = calcul_organisation(agents, maintenant)
    return {
        "heure": maintenant.isoformat(),
        "heures": heures,
        "agents": agents,
        "hors_fenetre": hors_fenetre,
        "titre": court(CONFIG["titre"], 60),
        "sous_titre": court(CONFIG["sous_titre"], 120),
        "erreur_config": ERREUR_CONFIG,
        "processus": processus_surveilles(),
        "commits": commits_projet(),
        "organisation": organisation,
        "donnees_salles": donnees_salles(organisation),
    }


# ---------------------------------------------------------------------------
# Organisation de l'entreprise (organisation.json, relu s'il change)
# ---------------------------------------------------------------------------
ORG = {"mtime": None, "donnees": None, "erreur": None, "regles": []}
ORG_VIDE = {"direction": {"nom": "La direction", "titre": "Direction"},
            "chef_projet": {"nom": "Claude", "titre": "Chef de projet"},
            "poles": [{"id": "divers", "nom": "Divers", "par_defaut": True, "chef": None, "sous_chefs": []}],
            "regles": [], "affectations": {}, "salles": []}


def normaliser(texte):
    """Minuscules, sans accents, apostrophes droites : « Tenue » et « tenues » se comparent simplement."""
    texte = unicodedata.normalize("NFD", str(texte or "").lower().replace("’", "'"))
    return "".join(c for c in texte if not unicodedata.combining(c))


def charger_organisation():
    """organisation.json, sinon le modèle organisation.exemple.json ; relu seulement quand le fichier change."""
    chemin = ICI / "organisation.json"
    if not chemin.exists():
        chemin = ICI / "organisation.exemple.json"
    try:
        cle = (str(chemin), chemin.stat().st_mtime)
    except OSError:
        cle = None
    if cle == ORG["mtime"] and ORG["donnees"] is not None:
        return ORG["donnees"]
    try:
        donnees = json.loads(chemin.read_text(encoding="utf-8-sig"))
        if not isinstance(donnees, dict) or not isinstance(donnees.get("poles"), list):
            raise ValueError("la clé « poles » doit être une liste")
        ORG["erreur"] = None
    except (OSError, ValueError) as erreur:
        # fichier absent ou mal écrit : on garde la dernière version correcte et on le signale dans la page
        ORG["erreur"] = f"{chemin.name} illisible : {court(erreur, 160)}"
        donnees = ORG["donnees"] or ORG_VIDE
    regles = []
    for r in donnees.get("regles", []):
        if not isinstance(r, dict) or not r.get("vers"):
            continue
        mots = [m for m in (r.get("si") or []) if str(m).strip()]
        if mots:
            motif = re.compile("|".join(r"(?<![a-z0-9])" + re.escape(normaliser(m)) for m in mots))
            regles.append((motif, r.get("dans", "description"), str(r["vers"])))
    ORG.update(mtime=cle, donnees=donnees, regles=regles)
    return donnees


def affecter(agent, donnees, poles_connus):
    """Renvoie (pôle, sous-chef ou None) pour un agent : affectation forcée par id, sinon première règle qui colle."""
    cible = (donnees.get("affectations") or {}).get(agent["id"])
    if not cible:
        textes = {"description": normaliser(agent["description"]), "role": normaliser(agent["role"])}
        textes["tout"] = textes["description"] + " " + textes["role"]
        for motif, dans, vers in ORG["regles"]:
            if motif.search(textes.get(dans, textes["tout"])):
                cible = vers
                break
    pole, _, sous = (cible or "").partition("/")
    if pole not in poles_connus:
        return None, None
    return pole, (sous if sous in poles_connus[pole] else None)


TRAVAIL = ("travaille", "réfléchit")       # un agent dans ces états « travaille » pour son chef


def compte(agents):
    return {"au_travail": sum(a["statut"] in TRAVAIL for a in agents),
            "en_pause": sum(a["statut"] == "en pause" for a in agents),
            "termines": sum(a["statut"] == "terminé" for a in agents),
            "interrompus": sum(a["statut"] == "arrêté" for a in agents),
            "total": len(agents)}


def poste_encadrant(identifiant, fiche, equipe, couleur, defaut_titre):
    c = compte(equipe)
    n = c["au_travail"]
    return {
        "id": identifiant, "nom": court(fiche.get("nom") or "Poste à pourvoir", 60),
        "titre": court(fiche.get("titre") or defaut_titre, 80), "couleur": fiche.get("couleur") or couleur,
        "statut": "supervise" if n else "disponible",
        "texte": f"Supervise {n} agent{'s' if n > 1 else ''}" if n else "Disponible",
        **c,
    }


class JournalVide(Journal):
    def __init__(self):
        super().__init__("claude", ICI / "aucun-journal.jsonl")

    def mettre_a_jour(self):
        pass


def fiche_chef_projet(donnees, agents, maintenant):
    session = session_principale()
    j = journal("claude", session, DEPART_FIN_CHEF) if session else JournalVide()
    fiche = donnees.get("chef_projet") or {}
    au_travail = sum(a["statut"] in TRAVAIL for a in agents)
    dernier = iso_vers_dt(j.dernier)
    ecart = (maintenant - dernier).total_seconds() if dernier else None
    actions = j.actions[::-1]
    en_cours = list(j.en_attente.values())
    if ecart is not None and (ecart < TRAVAILLE_S or (j.en_attente and not j.fini and ecart < PAUSE_S)):
        statut = "travaille"
        texte = (en_cours[-1]["texte"] if en_cours else actions[0]["texte"] if actions else "Travaille")
    elif au_travail:
        statut, texte = "supervise", f"Supervise {au_travail} agent{'s' if au_travail > 1 else ''} au travail"
    elif ecart is not None and ecart < PAUSE_S:
        statut, texte = "réfléchit", "Fait le point"
    else:
        statut, texte = "disponible", "Attend les consignes de la direction"
    return {
        "id": "claude", "nom": court(fiche.get("nom") or "Claude", 60),
        "description": court(fiche.get("nom") or "Claude", 60),
        "titre": court(fiche.get("titre") or "Chef de projet", 80),
        "role": court(fiche.get("titre") or "Chef de projet", 80),
        "mission": court(fiche.get("mission") or "", 200),
        "couleur": fiche.get("couleur") or "#d2a8ff", "statut": statut, "texte": texte,
        "debut": j.debut, "dernier": j.dernier,
        "inactif_s": int(ecart) if ecart is not None else None,
        "duree_s": max(0, int((maintenant - iso_vers_dt(j.debut)).total_seconds())) if j.debut else 0,
        "outils": j.outils, "derniere_action": texte, "actions": actions,
        "fichiers": list(reversed(j.fichiers))[:20], "pensee": j.pensee,
        "agents_au_travail": au_travail, "copie": None, "git": None,
    }


def calcul_organisation(agents, maintenant):
    donnees = charger_organisation()
    poles_def = [p for p in donnees.get("poles", []) if isinstance(p, dict) and p.get("id")]
    connus = {p["id"]: {s.get("id") for s in p.get("sous_chefs") or [] if isinstance(s, dict)} for p in poles_def}
    defaut = next((p["id"] for p in poles_def if p.get("par_defaut")), None)
    if defaut is None:                      # pas de pôle « Divers » déclaré : on en ajoute un
        poles_def.append({"id": "divers", "nom": "Divers", "chef": None, "sous_chefs": [], "par_defaut": True})
        connus["divers"], defaut = set(), "divers"
    for a in agents:
        pole, sous = affecter(a, donnees, connus)
        a["pole"], a["sous_chef"] = (pole, sous) if pole else (defaut, None)
    poles = []
    for p in poles_def:
        couleur = p.get("couleur") or "#8b949e"
        membres = [a for a in agents if a["pole"] == p["id"]]
        sous_chefs = []
        for s in p.get("sous_chefs") or []:
            if not isinstance(s, dict) or not s.get("id"):
                continue
            equipe = [a for a in membres if a["sous_chef"] == s["id"]]
            sc = poste_encadrant(f"sc:{p['id']}/{s['id']}", s, equipe, couleur, "Sous-chef")
            sc["equipe"] = court(s.get("equipe") or s.get("titre") or "", 60)
            sc["agents"] = [a["id"] for a in equipe]
            sous_chefs.append(sc)
        chef = poste_encadrant(f"chef:{p['id']}", p["chef"], membres, couleur, "Chef de pôle") \
            if isinstance(p.get("chef"), dict) else None
        poles.append({
            "id": p["id"], "nom": court(p.get("nom") or p["id"], 50), "couleur": couleur,
            "description": court(p.get("description") or "", 160), "par_defaut": bool(p.get("par_defaut")),
            "chef": chef, "sous_chefs": sous_chefs,
            "direct": [a["id"] for a in membres if not a["sous_chef"]],
            "apercus": apercus(p.get("apercus")),
            **compte(membres),
        })
    direction = donnees.get("direction") or {}
    return {
        "erreur": ORG["erreur"],
        "direction": {"id": "direction", "nom": court(direction.get("nom") or "La direction", 60),
                      "titre": court(direction.get("titre") or "Direction", 80),
                      "mission": court(direction.get("mission") or "", 200),
                      "couleur": direction.get("couleur") or "#f0c674"},
        "chef_projet": fiche_chef_projet(donnees, agents, maintenant),
        "poles": poles,
        "salles": plan_des_salles(donnees, poles),
    }


SALLES_DEFAUT = [
    {"id": "direction", "nom": "Bureau de la direction", "type": "direction"},
    {"id": "organigramme", "nom": "Organigramme", "type": "organigramme"},
    {"type": "poles"},
    {"id": "machines", "nom": "Salle des machines", "type": "machines"},
    {"id": "reunion", "nom": "Salle de réunion", "type": "reunion"},
    {"id": "livraison", "nom": "Salle de livraison", "type": "livraison"},
    {"id": "cafeteria", "nom": "Cafétéria", "type": "cafeteria"},
    {"id": "archives", "nom": "Archives", "type": "archives"},
]


def plan_des_salles(donnees, poles):
    """Liste des salles dans l'ordre de la barre du haut. {"type": "poles"} sans liste = une salle par pôle restant."""
    salles, places = [], set()
    config = [s for s in (donnees.get("salles") or SALLES_DEFAUT) if isinstance(s, dict)]
    for s in config:
        if s.get("type") == "poles" and s.get("poles"):
            places.update(s["poles"])
    for s in config:
        type_ = s.get("type")
        if type_ == "poles" and not s.get("poles"):
            for p in poles:
                if p["id"] not in places and (p["total"] or not p["par_defaut"]):
                    salles.append({"id": "pole-" + p["id"], "nom": p["nom"], "type": "poles", "poles": [p["id"]],
                                   "couleur": p["couleur"]})
                    places.add(p["id"])
        elif type_:
            salles.append({"id": str(s.get("id") or type_), "nom": court(s.get("nom") or type_, 40), "type": type_,
                           "poles": list(s.get("poles") or []), "couleur": s.get("couleur")})
    return salles


# ---------------------------------------------------------------------------
# Aperçus des graphistes (images PNG déclarées dans organisation.json, servies par /apercu/<id>)
# ---------------------------------------------------------------------------
APERCUS = {}            # id -> chemin : seuls ces fichiers peuvent être servis


def apercus(config):
    if not isinstance(config, dict) or not config.get("dossier"):
        return []

    def calcul():
        dossier = Path(config["dossier"])
        trouves = {}
        for motif in config.get("motifs") or ["**/*.png"]:
            for f in dossier.glob(motif):
                if f.suffix.lower() == ".png" and not FICHIER_SENSIBLE.search(str(f)):
                    trouves[f] = f.stat().st_mtime
        liste = []
        for f, mtime in sorted(trouves.items(), key=lambda x: -x[1])[:int(config.get("max", 12))]:
            ident = hashlib.md5(str(f).encode()).hexdigest()[:12]
            APERCUS[ident] = f
            relatif = f.relative_to(dossier).with_suffix("")
            liste.append({"id": ident, "titre": court(" · ".join(relatif.parts), 70),
                          "date": datetime.fromtimestamp(mtime).isoformat(timespec="minutes")})
        return liste

    try:
        return en_cache(("apercus", json.dumps(config, sort_keys=True)), 60, calcul)
    except (OSError, ValueError):
        return []


# ---------------------------------------------------------------------------
# Données des salles (version jouable, machines, réunion, livraison) : lues seulement quand le fichier change
# ---------------------------------------------------------------------------
def selon_fichier(cle, chemin, calcul, defaut=None):
    """Résultat mis en cache tant que la date de modification du fichier ne bouge pas."""
    try:
        mtime = Path(chemin).stat().st_mtime
    except OSError:
        return defaut
    return en_cache((cle, str(chemin), mtime), 24 * 3600, lambda: calcul(mtime))


def lire_texte(chemin):
    brut = Path(chemin).read_bytes()
    if brut[:2] in (b"\xff\xfe", b"\xfe\xff") or (len(brut) > 1 and brut[1:2] == b"\x00"):
        return brut.decode("utf-16", errors="replace")
    return brut.decode("utf-8-sig", errors="replace")


def version_en_service():
    """Les deux premières lignes du fichier réglé dans projet.fichier_version (ex. « Version 1.2.0 », « déployée le … »)."""
    if not VERSION_FICHIER:
        return None

    def calcul(mtime):
        lignes = [l.strip() for l in lire_texte(VERSION_FICHIER).splitlines() if l.strip()][:2]
        return {"titre": court(lignes[0] if lignes else "Version en service", 120),
                "deploiement": court(lignes[1], 120) if len(lignes) > 1 else "",
                "modifie": datetime.fromtimestamp(mtime).isoformat(timespec="minutes")}
    return selon_fichier("version", VERSION_FICHIER, calcul)


def chaine_controle():
    """Dernier journal de contrôle (machines.journaux_controle) : étapes « ==> », lignes OK / KO, « FIN » à la fin."""
    if not LOGS:
        return None
    try:
        journaux = sorted((f for f in LOGS.glob(LOGS_MOTIF) if f.is_file()), key=lambda f: f.stat().st_mtime)
    except OSError:
        return None
    if not journaux:
        return None
    dernier = journaux[-1]

    def calcul(mtime):
        lignes = [l.rstrip() for l in lire_texte(dernier).splitlines()]
        etapes, codes, bilan = [], [], ""
        for l in lignes:
            s = masquer(l.strip())
            if s.startswith("==>"):
                etapes.append({"titre": court(s[3:].strip(), 110), "resultat": "", "details": []})
            elif re.match(r"^(OK|KO)\b", s) and etapes:
                e = etapes[-1]
                ok = s.startswith("OK")
                e["resultat"] = "KO" if (not ok or e["resultat"] == "KO") else "OK"
                if len(e["details"]) < 3:
                    e["details"].append(court(s, 110))
            elif re.match(r"^[A-ZÉ_ ]+ code=-?\d+$", s):
                codes.append(s)
            elif re.match(r"(?i)^\W*(bilan|summary)\b", s):
                bilan = court(s.replace("*", ""), 120)
        fini = bool(lignes) and any(l.strip() == "FIN" for l in lignes[-3:])
        return {"fichier": dernier.name, "modifie": datetime.fromtimestamp(mtime).isoformat(timespec="seconds"),
                "fini": fini, "etapes": etapes[-25:], "codes": codes[-6:], "bilan": bilan,
                "ok": sum(e["resultat"] == "OK" for e in etapes), "ko": sum(e["resultat"] == "KO" for e in etapes)}

    r = selon_fichier("chaine", dernier, calcul)
    if r:
        r = dict(r)
        recent = time.time() - dernier.stat().st_mtime < 1800
        r["en_cours"] = not r["fini"] and recent
        derniere = r["etapes"][-1]["titre"] if r["etapes"] else ""
        r["etape_en_cours"] = derniere if r["en_cours"] else ""
    return r


def durees_controle():
    """machines.durees_csv : colonnes date;commit;mode;etape;secondes;resultat (une ligne « TOTAL » par contrôle)."""
    if not DUREES:
        return []

    def calcul(mtime):
        groupes = {}
        for ligne in csv.DictReader(io.StringIO(lire_texte(DUREES)), delimiter=";"):
            cle = (ligne.get("date"), ligne.get("commit"), ligne.get("mode"))
            g = groupes.setdefault(cle, {"date": cle[0], "commit": cle[1], "mode": cle[2], "etapes": [],
                                         "total_s": None, "resultat": ""})
            try:
                secondes = int(float(ligne.get("secondes") or 0))
            except ValueError:
                secondes = 0
            if (ligne.get("etape") or "").upper() == "TOTAL":
                g["total_s"], g["resultat"] = secondes, ligne.get("resultat") or ""
            else:
                g["etapes"].append({"etape": court(ligne.get("etape") or "", 80), "secondes": secondes,
                                    "resultat": ligne.get("resultat") or ""})
        liste = list(groupes.values())[-8:][::-1]
        for g in liste:
            if g["total_s"] is None:
                g["total_s"] = sum(e["secondes"] for e in g["etapes"])
                g["resultat"] = "KO" if any(e["resultat"] == "KO" for e in g["etapes"]) else "en cours ?"
        return liste
    return selon_fichier("durees", DUREES, calcul, [])


def sans_markdown(texte):
    return re.sub(r"\*\*|`", "", texte)


def section_changelog(texte, titre):
    """Lignes de la section « ## [titre] » jusqu'au titre de niveau 2 suivant."""
    m = re.search(r"^## \[" + re.escape(titre) + r"\][^\n]*\n(.*?)(?=^## \[|\Z)", texte, re.S | re.M)
    return m.group(1) if m else ""


SECTIONS_EN_ATTENTE = ("Non publié", "Unreleased")


def feuille_de_route(chemin=None):
    """Cases à cocher d'un fichier Markdown : « - [ ] à faire », « - [x] fait », regroupées sous leurs titres."""
    chemin = chemin or FEUILLE
    if not chemin:
        return None

    def calcul(mtime):
        taches, rubrique = [], ""
        for l in lire_texte(chemin).splitlines():
            titre = re.match(r"^#{1,4}\s+(.+)$", l)
            if titre:
                rubrique = court(sans_markdown(titre.group(1)), 60)
                continue
            m = re.match(r"^\s*[-*+]\s+\[([ xX~-])\]\s+(.+)$", l)
            if m:
                etat = {" ": "à faire", "x": "fait", "X": "fait", "~": "en cours", "-": "en cours"}[m.group(1)]
                taches.append({"rubrique": rubrique, "etat": etat, "texte": court(sans_markdown(m.group(2)), 200)})
        return {"fichier": Path(chemin).name, "modifie": datetime.fromtimestamp(mtime).isoformat(timespec="minutes"),
                "taches": taches[:200], "faites": sum(x["etat"] == "fait" for x in taches), "total": len(taches)}
    return selon_fichier("feuille", chemin, calcul)


def reunion():
    def non_publie(mtime):
        texte = lire_texte(CHANGELOG)
        bloc = next((section_changelog(texte, s) for s in SECTIONS_EN_ATTENTE if section_changelog(texte, s)), "")
        elements, rubrique = [], ""
        for l in bloc.splitlines():
            if l.startswith("### "):
                rubrique = l[4:].strip()
            elif l.startswith("- "):
                elements.append({"rubrique": rubrique, "texte": court(sans_markdown(l[2:]), 220)})
        return elements

    def decisions(_mtime):
        liste = []
        for f in sorted(ADR.glob("[0-9]*.md"), key=lambda f: f.name)[-10:][::-1]:
            lignes = lire_texte(f).splitlines()[:12]
            titre = next((l.lstrip("# ").strip() for l in lignes if l.startswith("#")), f.stem)
            statut = next((sans_markdown(l).split(":", 1)[-1].strip() for l in lignes
                           if re.search(r"(?i)\b(statut|status)\b", l)), "")
            liste.append({"titre": court(titre, 140), "statut": court(statut, 40)})
        return liste

    return {"feuille": feuille_de_route(),
            "changelog": CHANGELOG.name if CHANGELOG else "",
            "non_publie": selon_fichier("non_publie", CHANGELOG, non_publie, []) if CHANGELOG else [],
            "dossier_decisions": CONFIG["projet"]["decisions"] if ADR else "",
            "decisions": selon_fichier("adr", ADR, decisions, []) if ADR else []}


MOTS_DEPLOYEE = ("déployée", "deployee", "deployed", "en service", "released")


def livraison():
    def versions(_mtime):
        liste = []
        texte = lire_texte(CHANGELOG)
        for m in re.finditer(r"^## \[v?(\d+\.\d+(?:\.\d+)?[^\]]*)\]\s*(.*)$", texte, re.M):
            morceaux = [x.strip() for x in re.split(r"\s+[—–-]\s+|^[—–-]\s*", m.group(2)) if x.strip()]
            date = morceaux[0] if morceaux else ""
            titre = " — ".join(morceaux[1:])
            ajouts = len(re.findall(r"^- ", section_changelog(texte, m.group(1)), re.M))
            liste.append({"version": court(m.group(1), 30), "date": court(date, 60), "titre": court(sans_markdown(titre), 200),
                          "deployee": any(mot in m.group(2).lower() for mot in MOTS_DEPLOYEE), "elements": ajouts})
        return liste

    branche = branche_principale(PROJET) if PROJET else ""
    commits = en_cache("commits_principale", CACHE_GIT_S, lambda: [
        dict(zip(("hash", "date", "texte"), (court(x, 120) for x in c.split("|", 2))))
        for c in git(PROJET, "log", branche, "--format=%h|%ad|%s", "--date=format:%d/%m %H:%M", "-10").splitlines()
        if c.count("|") >= 2]) if PROJET else []
    return {"versions": selon_fichier("versions", CHANGELOG, versions, []) if CHANGELOG else [],
            "changelog": CHANGELOG.name if CHANGELOG else "", "branche": branche, "commits": commits,
            "version": version_en_service()}


def donnees_salles(organisation):
    """Tout ce que les salles hors open space affichent ; chaque lecture est en cache (fichier inchangé = rien relu)."""
    def sur(calcul, defaut=None):
        try:
            return calcul()
        except Exception as erreur:          # un fichier en cours d'écriture ne doit pas faire tomber l'état
            print("Salle : lecture impossible :", erreur)
            return defaut
    return {
        "projet": bool(PROJET),
        "version": sur(version_en_service),
        "machines": {"processus": processus_surveilles(), "chaine": sur(chaine_controle),
                     "chaine_reglee": bool(LOGS), "durees": sur(durees_controle, []), "durees_reglees": bool(DUREES)},
        "reunion": sur(reunion, {}),
        "livraison": sur(livraison, {}),
        "chat": bool(CONFIG["chat"]["actif"]),
    }


# ---------------------------------------------------------------------------
# Chat avec Claude : on écrit dans la page, le serveur fait répondre Claude Code (« claude -p », sans fenêtre).
# Une seule conversation, reprise d'un message à l'autre (--resume) et enregistrée dans chat.json.
# Un seul message à la fois. Claude peut agir sur l'ordinateur : le chat n'est servi qu'aux adresses de
# chat.reseaux_autorises (ce PC par défaut), et seulement à la page de la salle elle-même.
# ---------------------------------------------------------------------------
CHAT_TEXTE_MAX = 8000        # longueur maximale d'un message
CHAT_MESSAGES_MAX = 400      # messages gardés dans chat.json
CHAT_ENTETE = "X-Salle-Chat"  # en-tête exigé : une autre page web ne peut pas l'envoyer à votre place
NOM_PC = socket.gethostname().lower()
CHAT_SECRET = re.compile(r"(?i)((?:api[_-]?key|apikey|token|secret|password|mot[_ ]de[_ ]passe|passwd|bearer|"
                         r"authorization|xi-api-key)[\"']?\s*[:=]\s*[\"']?)[^\s\"',;]{6,}")
# Variables posées par une session Claude Code parente : si le serveur a été lancé depuis Claude Code,
# elles ne doivent pas suivre (le Claude du chat se croirait sous-session).
VARIABLES_SESSION_PARENTE = {
    "CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT", "CLAUDE_AGENT_SDK_VERSION", "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_CHILD_NOTES_DIR", "CLAUDE_CODE_EXECPATH",
    "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_SESSION_ATTENDED",
    "CLAUDE_CODE_SSE_PORT", "CLAUDE_CODE_ENABLE_SDK_FILE_CHECKPOINTING", "CLAUDE_CODE_STARTUP_FAILURE_RESULTS",
    "CLAUDE_CODE_EMIT_STARTUP_TIMING", "CLAUDE_CODE_STARTER_READS_FOLDER_SETTINGS", "CLAUDE_CODE_QUESTION_PREVIEW_FORMAT",
    "CLAUDE_CODE_HOST_HONORS_DEFAULT_TO_NO_IN_DIFF", "CLAUDE_CODE_ENABLE_TASKS",
}
CONSIGNE_CHAT = (
    "Tu réponds dans le chat de la « Salle des agents », la page web qui montre en direct ton travail et celui de tes "
    "sous-agents. La personne qui t'écrit dirige le projet ; elle écrit souvent des messages courts, parfois depuis un "
    "téléphone. Réponds dans la langue de son message, court et simple : phrases complètes, pas de tableau. "
    "Si le dossier de travail contient un CLAUDE.md, suis ses règles. "
    "Chaque message est un tour sans fenêtre : ce qui doit continuer après ta réponse (compilation longue, tests) "
    "doit être lancé détaché, et tu dis comment suivre. Une autre session Claude peut travailler en même temps sur le "
    "même projet : avant une action lourde (fusion, déploiement), vérifie qu'elle n'est pas déjà en cours. "
    "N'affiche jamais de clé, de mot de passe ni de jeton. Jamais d'achat, d'abonnement ni de compte créé sans accord."
)


def claude_exe():
    voulu = CONFIG["chat"]["claude"]
    if voulu:
        voulu = os.path.expanduser(voulu)
        return voulu if Path(voulu).exists() else shutil.which(voulu)
    trouve = shutil.which("claude")
    if trouve:
        return trouve
    for nom in ("claude.exe", "claude"):
        local = Path(os.path.expanduser("~")) / ".local/bin" / nom
        if local.exists():
            return str(local)
    return None


def dossier_chat():
    for d in (CONFIG["chat"]["dossier"], CONFIG["projet"]["dossier"]):
        if d and Path(os.path.expanduser(d)).is_dir():
            return str(Path(os.path.expanduser(d)))
    return os.path.expanduser("~")


def chat_masquer(texte):
    """Dans une réponse de Claude on ne masque que les secrets évidents : les chemins et le texte restent lisibles."""
    return CHAT_SECRET.sub(r"\1•••", SECRET_PREFIXE.sub("•••", str(texte)))


class Chat:
    def __init__(self, fichier):
        self.fichier = Path(fichier)
        self.verrou = threading.RLock()
        self.messages = []          # {"n": numéro, "qui": "vous" | "claude" | "info" | "erreur", "texte", "h": heure Unix}
        self.conversation = uuid.uuid4().hex[:12]   # change quand on repart de zéro : la page se vide
        self.session = None         # identifiant de la session Claude Code à reprendre
        self.numero = 0
        self.processus = None
        self.action = ""            # ce que Claude fait en ce moment
        self.debut = 0.0
        self.arret_demande = False
        self.charger()

    # ----- enregistrement -----
    def charger(self):
        try:
            d = json.loads(self.fichier.read_text(encoding="utf8"))
            self.messages = [m for m in d.get("messages", []) if isinstance(m, dict) and "texte" in m]
            self.conversation = d.get("conversation") or self.conversation
            self.session = d.get("session") or None
            self.numero = max([m.get("n", 0) for m in self.messages] + [0])
        except (OSError, ValueError, AttributeError):
            pass

    def enregistrer(self):
        d = {"conversation": self.conversation, "session": self.session, "messages": self.messages[-CHAT_MESSAGES_MAX:]}
        try:
            temporaire = self.fichier.with_suffix(".tmp")
            temporaire.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf8")
            os.replace(temporaire, self.fichier)
        except OSError as erreur:
            print("Chat : enregistrement impossible :", erreur)

    def ajouter(self, qui, texte):
        texte = str(texte).strip()
        if not texte:
            return
        with self.verrou:
            self.numero += 1
            self.messages.append({"n": self.numero, "qui": qui, "texte": texte, "h": int(time.time())})
            del self.messages[:-CHAT_MESSAGES_MAX]
            self.enregistrer()

    # ----- ce que lit la page -----
    def etat(self, apres=0, conversation=""):
        with self.verrou:
            tout = conversation != self.conversation
            occupe = self.processus is not None
            return {"conversation": self.conversation,
                    "messages": [m for m in self.messages if tout or m["n"] > apres],
                    "occupe": occupe,
                    "action": self.action if occupe else "",
                    "depuis_s": int(time.time() - self.debut) if occupe else 0}

    # ----- envoi d'un message -----
    def commande(self, exe):
        c = CONFIG["chat"]
        commande = [exe, "-p", "--output-format", "stream-json", "--verbose",
                    "--append-system-prompt", CONSIGNE_CHAT + (" " + c["consigne"] if c["consigne"] else "")]
        if c["mode_autorisations"]:
            commande += ["--permission-mode", str(c["mode_autorisations"])]
        if c["modele"]:
            commande += ["--model", str(c["modele"])]
        if self.session:
            commande += ["--resume", self.session]
        return commande

    def envoyer(self, texte):
        texte = str(texte or "").strip()
        if not texte:
            return False, "Message vide."
        if len(texte) > CHAT_TEXTE_MAX:
            return False, f"Message trop long ({len(texte)} caractères, {CHAT_TEXTE_MAX} au plus)."
        exe = claude_exe()
        if not exe:
            return False, ("Claude Code est introuvable sur ce PC. Installez-le (https://claude.com/claude-code) "
                           "ou indiquez son chemin dans config.json, clé chat.claude.")
        with self.verrou:
            if self.processus is not None:
                return False, "Claude répond encore au message précédent. Attendez la fin, ou appuyez sur Arrêter."
            environnement = {k: v for k, v in os.environ.items() if k.upper() not in VARIABLES_SESSION_PARENTE}
            options = {"creationflags": SANS_FENETRE} if WINDOWS else {"start_new_session": True}
            try:
                processus = subprocess.Popen(self.commande(exe), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.PIPE, cwd=dossier_chat(), env=environnement, **options)
            except OSError as erreur:
                return False, f"Claude Code ne démarre pas : {erreur}"
            self.ajouter("vous", texte)
            self.processus, self.action, self.debut, self.arret_demande = processus, "Lit votre message", time.time(), False
        threading.Thread(target=self._suivre, args=(processus, texte), daemon=True).start()
        return True, ""

    def _suivre(self, processus, texte):
        erreurs = []

        def lire_erreurs():
            for ligne in processus.stderr:
                erreurs.append(ligne.decode("utf8", "replace").strip())
                del erreurs[:-20]
        threading.Thread(target=lire_erreurs, daemon=True).start()
        a_repondu = False
        try:
            processus.stdin.write(texte.encode("utf8"))
            processus.stdin.close()
            for brut in processus.stdout:
                try:
                    evenement = json.loads(brut.decode("utf8", "replace"))
                except ValueError:
                    continue
                if isinstance(evenement, dict):
                    a_repondu = self._evenement(evenement) or a_repondu
        except OSError as erreur:
            erreurs.append(str(erreur))
        code = processus.wait()
        with self.verrou:
            if self.arret_demande:
                self.ajouter("info", "Arrêté à votre demande.")
            elif code != 0 and not a_repondu:
                detail = " ".join(e for e in erreurs if e)[-600:]
                if "No conversation found" in detail:
                    self.session = None
                    self.ajouter("erreur", "L'ancienne conversation n'existe plus. Renvoyez votre message : une nouvelle commence.")
                else:
                    self.ajouter("erreur", "Claude n'a pas pu répondre. " + chat_masquer(detail or f"(code {code})"))
            self.processus, self.action = None, ""
            self.enregistrer()

    def _evenement(self, e):
        """Traite une ligne du flux de Claude Code. Renvoie True si un texte a été affiché."""
        affiche = False
        if e.get("session_id") and e.get("type") in ("system", "result") and not e.get("parent_tool_use_id"):
            with self.verrou:
                if self.session != e["session_id"]:
                    self.session = e["session_id"]
                    self.enregistrer()
        if e.get("type") == "assistant" and not e.get("parent_tool_use_id"):     # les sous-agents ne parlent pas ici
            for bloc in (e.get("message") or {}).get("content") or []:
                if not isinstance(bloc, dict):
                    continue
                if bloc.get("type") == "text" and str(bloc.get("text") or "").strip():
                    self.ajouter("claude", chat_masquer(bloc["text"]))
                    self.action = "Continue"
                    affiche = True
                elif bloc.get("type") == "tool_use":
                    self.action = court(decrire(str(bloc.get("name") or ""), bloc.get("input") or {}), 90)
                elif bloc.get("type") == "thinking":
                    self.action = "Réfléchit"
        elif e.get("type") == "result" and (e.get("is_error") or e.get("subtype") not in (None, "success")):
            if not self.arret_demande:
                self.ajouter("erreur", chat_masquer(e.get("result") or "Claude s'est arrêté avant la fin (" + str(e.get("subtype")) + ")."))
                affiche = True
        return affiche

    # ----- arrêt, remise à zéro -----
    def arreter(self):
        with self.verrou:
            processus = self.processus
            if processus is None:
                return False
            self.arret_demande = True
        try:        # Claude et tout ce qu'il a lancé dans ce tour
            if WINDOWS:
                subprocess.run(["taskkill", "/PID", str(processus.pid), "/T", "/F"], capture_output=True, timeout=15,
                               creationflags=SANS_FENETRE)
            else:
                os.killpg(processus.pid, signal.SIGTERM)
        except (OSError, subprocess.SubprocessError):
            processus.kill()
        return True

    def nouvelle(self):
        if self.arreter():
            for _ in range(50):
                if self.processus is None:
                    break
                time.sleep(0.1)
        with self.verrou:
            self.messages, self.session, self.numero = [], None, 0
            self.conversation = uuid.uuid4().hex[:12]
            self.enregistrer()


CHAT = None          # créé au lancement du serveur


def reseaux_chat():
    reseaux = []
    for r in CONFIG["chat"]["reseaux_autorises"] or []:
        try:
            reseaux.append(ipaddress.ip_network(str(r), strict=False))
        except ValueError:
            print("Chat : réseau ignoré dans config.json :", r)
    return reseaux


RESEAUX_CHAT = reseaux_chat()


def dans_reseaux(adresse):
    try:
        ip = ipaddress.ip_address(adresse)
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return any(ip.version == r.version and ip in r for r in RESEAUX_CHAT)


def separer_hote(hote_complet):
    """« [::1]:8765 » -> « ::1 », « pc:8765 » -> « pc »."""
    if hote_complet.startswith("["):
        return hote_complet[1:].split("]", 1)[0]
    return hote_complet.rsplit(":", 1)[0] if hote_complet.count(":") == 1 else hote_complet


def chat_autorise(requete, ecriture=False):
    """Chat servi seulement aux adresses autorisées, sous un nom d'hôte connu, et depuis la page de la salle."""
    if not CONFIG["chat"]["actif"] or not dans_reseaux(requete.client_address[0]):
        return False
    hote_complet = (requete.headers.get("Host") or "").strip().lower()
    hote = separer_hote(hote_complet)
    noms = {"localhost", NOM_PC} | {str(n).lower() for n in CONFIG["chat"]["noms_hote"] or []}
    if hote not in noms and not dans_reseaux(hote):
        return False          # protège d'un site qui se ferait passer pour la salle (« DNS rebinding »)
    origine = requete.headers.get("Origin")
    if origine and urlparse(origine).netloc.lower() != hote_complet:
        return False
    return not ecriture or requete.headers.get(CHAT_ENTETE) == "1"


PAGES = {"/": "salle.html", "/bureau": "salle.html", "/salle": "salle.html", "/index.html": "salle.html"}
REFUS_CHAT = "Le chat avec Claude n'est ouvert qu'aux appareils autorisés dans config.json (chat.reseaux_autorises)."


class Gestionnaire(BaseHTTPRequestHandler):
    server_version = "SalleDesAgents/" + VERSION
    sys_version = ""

    def repondre(self, corps, type_, code=200, cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if type_.startswith("text/html"):
            self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def repondre_json(self, donnees, code=200):
        self.repondre(json.dumps(donnees, ensure_ascii=False).encode("utf8"), "application/json; charset=utf-8", code)

    def do_POST(self):
        chemin = urlparse(self.path).path.rstrip("/")
        if chemin not in ("/api/chat", "/api/chat/arreter", "/api/chat/nouveau"):
            self.send_error(404)
            return
        # Le corps est lu avant toute réponse : répondre sans l'avoir lu fait couper la
        # connexion par Windows, et le navigateur ne verrait jamais le message d'erreur.
        try:
            taille = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            taille = -1
        if not 0 <= taille <= 4 * CHAT_TEXTE_MAX + 200:
            self.close_connection = True
            self.repondre_json({"erreur": "Message illisible."}, 400)
            return
        try:
            corps = self.rfile.read(taille)
        except OSError:
            return
        if not chat_autorise(self, ecriture=True):
            self.repondre_json({"erreur": REFUS_CHAT}, 403)
            return
        try:
            donnees = json.loads(corps.decode("utf8") or "{}")
            if not isinstance(donnees, dict):
                raise ValueError
        except ValueError:
            self.repondre_json({"erreur": "Message illisible."}, 400)
            return
        if chemin == "/api/chat/arreter":
            CHAT.arreter()
        elif chemin == "/api/chat/nouveau":
            CHAT.nouvelle()
        else:
            ok, erreur = CHAT.envoyer(donnees.get("texte"))
            if not ok:
                self.repondre_json({"erreur": erreur}, 409)
                return
        self.repondre_json({"ok": True})

    def do_GET(self):
        url = urlparse(self.path)
        chemin = url.path.rstrip("/") or "/"
        if chemin == "/api/chat":
            if not chat_autorise(self):
                self.repondre_json({"erreur": REFUS_CHAT, "actif": bool(CONFIG["chat"]["actif"])}, 403)
                return
            parametres = parse_qs(url.query)
            try:
                apres = int(parametres.get("apres", ["0"])[0])
            except ValueError:
                apres = 0
            self.repondre_json(CHAT.etat(apres, parametres.get("conversation", [""])[0]))
        elif chemin == "/api/etat":
            try:
                heures = max(0.0, float(parse_qs(url.query).get("heures", [HEURES_DEFAUT])[0]))
            except ValueError:
                heures = HEURES_DEFAUT
            self.repondre_json(etat_complet(heures))
        elif chemin.startswith("/apercu/"):
            # seules les images listées par apercus() (dossiers déclarés dans organisation.json) sont servies
            fichier = APERCUS.get(chemin[len("/apercu/"):].removesuffix(".png"))
            try:
                corps = fichier.read_bytes() if fichier else None
            except OSError:
                corps = None
            if corps is None:
                self.send_error(404)
                return
            self.repondre(corps, "image/png", cache="max-age=300")
        elif chemin in PAGES:
            self.repondre((ICI / PAGES[chemin]).read_bytes(), "text/html; charset=utf-8")
        else:
            self.send_error(404)

    def log_message(self, *args):
        pass


def port_occupe(hote, port):
    try:
        with socket.create_connection(("127.0.0.1" if hote in ("0.0.0.0", "::", "") else hote, port), timeout=1):
            return True
    except OSError:
        return False


def main(arguments=None):
    import argparse
    import webbrowser
    global CHAT
    parseur = argparse.ArgumentParser(description="Salle des agents Claude : serveur local.")
    parseur.add_argument("--port", type=int, default=int(CONFIG["port"]), help="port (défaut : config.json ou 8765)")
    parseur.add_argument("--hote", default=str(CONFIG["hote"]), help="adresse d'écoute (défaut : 127.0.0.1)")
    parseur.add_argument("--ouvrir", action="store_true", help="ouvre la salle dans le navigateur")
    a = parseur.parse_args(arguments)
    adresse = f"http://127.0.0.1:{a.port}/"
    if port_occupe(a.hote, a.port):
        print(f"Le port {a.port} est déjà utilisé : la salle tourne sans doute déjà. {adresse}")
        if a.ouvrir:
            webbrowser.open(adresse)
        return 0
    if ERREUR_CONFIG:
        print(ERREUR_CONFIG)
    CHAT = Chat(ICI / os.path.expanduser(CONFIG["chat"]["fichier"] or "chat.json"))
    famille = socket.AF_INET6 if ":" in a.hote else socket.AF_INET
    ThreadingHTTPServer.address_family = famille
    serveur = ThreadingHTTPServer((a.hote, a.port), Gestionnaire)
    print(f"Salle des agents {VERSION} : {adresse}")
    if a.hote not in ("127.0.0.1", "localhost", "::1"):
        print(f"Visible sur le réseau ({a.hote}). Le chat reste limité à : {', '.join(map(str, RESEAUX_CHAT)) or 'personne'}.")
    if not claude_exe():
        print("Attention : Claude Code est introuvable, le chat ne pourra pas répondre.")
    if not dossiers_journaux():
        print(f"Aucun journal de Claude Code dans {dossier_claude() / 'projects'} pour l'instant.")
    # Première lecture des journaux en tâche de fond (quelques dizaines de secondes pour les gros journaux).
    threading.Thread(target=rafraichir_en_boucle, daemon=True).start()
    if a.ouvrir:
        threading.Timer(1.0, webbrowser.open, args=(adresse,)).start()
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        print("Salle fermée.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
