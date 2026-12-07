# Salle des agents Claude

**Voyez travailler Claude Code et ses sous-agents comme une équipe dans des bureaux, et parlez-lui depuis la même page.**

La Salle des agents est un petit serveur local qui lit les journaux de [Claude Code](https://claude.com/claude-code)
sur votre ordinateur et les affiche en direct :

- chaque **sous-agent** a son bureau, son rôle, son pôle, ce qu'il fait en ce moment, ses derniers fichiers modifiés ;
- le **chef de projet** (votre session Claude Code principale) et la **direction** (vous) ont leur bureau ;
- un **organigramme**, une **salle des machines** (programmes lourds, journaux de build et de tests),
  une **salle de réunion** (feuille de route, travail pas encore publié, décisions), une **salle de livraison**
  (versions, derniers commits), une **cafétéria** (agents en pause) et des **archives** (agents terminés) ;
- un **chat « Parler à Claude »** : vous écrivez, Claude Code répond et peut agir sur votre projet.

Tout tourne chez vous : rien n'est envoyé ailleurs, à part ce que Claude Code envoie lui-même quand le chat l'utilise.

> Projet libre et non officiel, sans lien avec Anthropic. « Claude » et « Claude Code » sont des marques d'Anthropic.

![Un pôle de l'équipe : le chef, les sous-chefs et les agents à leur bureau](docs/captures/pole.png)

### ▶ Vidéo de présentation (1 min 11)

[![Vidéo de présentation de la Salle des agents Claude](docs/video/miniature.jpg)](docs/video/salle-des-agents-claude.mp4)

*Cliquez sur l'image pour ouvrir la vidéo (voix off en français, sous-titrée).*

| | |
|---|---|
| ![Bureau de la direction](docs/captures/direction.png) | ![Organigramme](docs/captures/organigramme.png) |
| **Bureau de la direction** : vous, le chef de projet, la version en service | **Organigramme** : toute l'équipe, pôle par pôle |
| ![Le chat avec Claude](docs/captures/chat.png) | ![Salle de réunion](docs/captures/reunion.png) |
| **Parler à Claude** : le chat intégré | **Salle de réunion** : feuille de route, travail à publier, décisions |
| ![Salle des machines](docs/captures/machines.png) | ![Livraison](docs/captures/livraison.png) |
| **Salle des machines** : programmes surveillés, dernier contrôle | **Livraison** : versions et derniers commits |

*Captures prises avec la démo intégrée (équipe et projet fictifs).*

---

## Ce qu'il faut

- **Python 3.9 ou plus récent**, rien d'autre à installer : uniquement la bibliothèque standard.
  Windows : [python.org](https://www.python.org/downloads/), en cochant « Add python.exe to PATH ».
- **Claude Code**, installé et connecté avec votre propre compte. La salle lit ses journaux, et le chat l'utilise.
  Chaque message du chat consomme votre propre quota Claude.
- Windows, macOS ou Linux.

## Démarrer en 1 minute

1. Téléchargez le dossier (bouton **Code → Download ZIP** sur GitHub, ou `git clone`).
2. Lancez la salle :
   - **Windows** : double-cliquez sur `lancer.cmd` ;
   - **macOS / Linux** : `./lancer.sh` dans un terminal.
3. La page s'ouvre toute seule : <http://127.0.0.1:8765/>.

Sans aucun réglage, la salle montre **toutes vos sessions Claude Code** et leurs agents, avec une organisation
d'exemple (Développement, Qualité, Documentation, Divers). Lancez une tâche avec des sous-agents dans
Claude Code : les bureaux se remplissent.

Pour arrêter la salle : `arreter.cmd` (Windows) ou `./arreter.sh` (macOS / Linux).

### Essayer avec une équipe fictive

```sh
python demo/demo.py
```

La démo crée une équipe et un projet fictifs dans `demo/donnees`, puis ouvre la salle sur <http://127.0.0.1:8770/>.
Les agents « au travail » enchaînent de nouvelles actions tant que le script tourne. Pratique pour découvrir la salle
ou la montrer, sans agent réel ni compte Claude. Ctrl+C pour arrêter.
À la main : `python serveur.py --ouvrir`, puis Ctrl+C pour arrêter.

## L'adapter à votre projet

Trois fichiers facultatifs. Pour chacun, copiez le modèle `*.exemple.json` sans le mot « exemple », puis modifiez la copie.
Vos copies restent chez vous : elles sont exclues de git.

### `config.json` : votre projet et le chat

| Clé | À quoi elle sert |
|---|---|
| `titre`, `sous_titre` | Le nom affiché en haut de la page |
| `claude.projets` | Ne suivre que certains projets, par exemple `["C:/dev/mon-site"]`. Vide = tous |
| `projet.dossier` | Votre dépôt git : derniers commits, CHANGELOG, décisions, feuille de route |
| `projet.changelog` | Chemin du CHANGELOG. Les sections `## [1.2.0] - date` deviennent la frise des versions, `## [Unreleased]` / `## [Non publié]` ce qui attend |
| `projet.feuille_de_route` | Fichier Markdown à cases `- [ ]` / `- [x]` / `- [~]`, affiché en salle de réunion |
| `projet.decisions` | Dossier de décisions (`0001-titre.md`, avec une ligne « Statut : … ») |
| `projet.fichier_version` | Fichier texte : sa 1re ligne = version en service, sa 2e = date ou détail |
| `projet.dossier_copies` | Dossier des copies git de vos agents (`git worktree`), pour afficher leur branche et leurs commits |
| `machines.processus` | Programmes à surveiller : `[{"nom": "Docker", "exe": "Docker Desktop.exe"}]` |
| `machines.journaux_controle` | Dossier et motif de vos journaux de build ou de tests. Lignes lues : `==> étape`, `OK …`, `KO …`, et `FIN` en fin de journal |
| `chat.*` | Voir [Le chat](#le-chat-parler-à-claude) |
| `hote`, `port` | Adresse et port d'écoute. Défaut : `127.0.0.1:8765` |

Redémarrez la salle après avoir modifié `config.json`.

### `organisation.json` : votre équipe

Il décrit la direction, le chef de projet, les pôles, leurs chefs et sous-chefs, et surtout les **règles** qui rangent
chaque agent dans un pôle selon sa description ou son rôle :

```json
{ "si": ["test", "qa"], "dans": "description", "vers": "qualite/tests" }
```

Pour ajouter un pôle, ajoutez-le dans `poles` avec une règle : sa salle apparaît toute seule.
Le fichier est relu dès qu'il change, sans redémarrage. Le détail de chaque clé est en tête du fichier d'exemple.

### `agents.json` : retoucher un agent précis

Il force le rôle, la couleur ou la tâche d'un agent, ou le masque, d'après son identifiant.
L'identifiant est affiché quand on clique sur l'agent.

## Bien briefer vos agents

La salle devine le pôle et le rôle de chaque agent à partir de ce que Claude écrit en le lançant.
Le dossier [`prompts/`](prompts/) contient des prompts prêts à coller, avec trois règles simples :

1. la **description** de l'agent commence par son pôle : `Tests : panier`, `Interface : bouton de connexion` ;
2. sa **consigne** commence par son rôle : `Tu es le testeur de l'équipe…` / `You are the code reviewer…` ;
3. chaque agent travaille dans **sa propre copie git**, citée dans sa consigne.

Le dossier [`exemples/agents/`](exemples/agents/) contient des définitions d'agents (développeur, relecteur, testeur,
documentaliste). Copiez-les dans `.claude/agents/` de votre projet : Claude Code pourra les lancer par leur nom.

## Le chat « Parler à Claude »

Le bouton orange en bas à droite ouvre une messagerie avec Claude :

- **Fonctionnement** : chaque message lance `claude -p` dans le dossier réglé (`chat.dossier`, sinon `projet.dossier`,
  sinon votre dossier personnel). La conversation est reprise d'un message à l'autre et gardée dans `chat.json`.
- **Commandes** : **Entrée** envoie, **Maj+Entrée** passe à la ligne, **Arrêter** coupe la réponse en cours,
  **Nouvelle** repart de zéro.
- **Lien direct** : `http://127.0.0.1:8765/?chat` ouvre la salle avec le chat déjà ouvert, pratique en favori sur un téléphone.
- **Session séparée** : c'est une session Claude Code à part, qui ne voit pas vos autres conversations. Elle suit le
  `CLAUDE.md` du dossier, comme toute session.

Réglages, dans `config.json`, partie `chat` :

| Clé | Défaut | Rôle |
|---|---|---|
| `actif` | `true` | `false` retire complètement le chat |
| `mode_autorisations` | `acceptEdits` | Ce que Claude peut faire sans demander. `acceptEdits` : modifier des fichiers. `auto` : plus autonome, selon votre offre. `plan` : lecture seule |
| `modele` | (celui de Claude Code) | Par exemple `opus` ou `sonnet` |
| `consigne` | vide | Instructions ajoutées, par exemple « Réponds en anglais » |
| `reseaux_autorises` | ce PC seulement | Adresses qui peuvent utiliser le chat |
| `claude` | cherché tout seul | Chemin de l'exécutable `claude` s'il n'est pas trouvé |

## Sécurité

Le chat donne à Claude la main sur votre ordinateur. Ces protections sont donc actives par défaut :

- **Accès local** : la salle n'écoute que sur `127.0.0.1`, et seul ce PC peut l'ouvrir.
- **Salle sur le réseau** : avec `"hote": "0.0.0.0"`, la salle devient visible depuis le réseau, mais **le chat reste
  limité** aux adresses de `chat.reseaux_autorises`.
  - Pour l'utiliser depuis votre téléphone, préférez un réseau privé comme [Tailscale](https://tailscale.com) :
    ajoutez `"100.64.0.0/10"` à cette liste.
  - N'y mettez jamais tout votre réseau local, et n'exposez jamais la salle sur Internet.
- **Autres sites web** : ils ne peuvent pas envoyer de message à votre place. Le chat vérifie le nom d'hôte, l'origine
  de la requête et un en-tête propre à la page.
- **Ce qui est masqué** : les clés, jetons et mots de passe sont masqués dans les salles. Les fichiers sensibles
  (`.env`, `secrets`…) y apparaissent comme « fichier protégé ».
- **Mode à éviter** : `bypassPermissions` dans `chat.mode_autorisations` laisserait Claude tout faire sans aucune
  vérification.

## Comment ça marche

Claude Code écrit un journal par session dans `~/.claude/projects/<projet>/<session>.jsonl`, et un journal par
sous-agent dans `<session>/subagents/agent-<id>.jsonl`. La salle :

- relit ces fichiers au fil de l'eau, sans relire ce qu'elle a déjà lu ;
- en déduit l'état de chaque agent :
  - **travaille** : action il y a moins de 90 s ;
  - **réfléchit** ;
  - **en pause** : plus de 10 min sans action ;
  - **terminé** : rapport remis ;
  - **interrompu** : plus de 2 h sans action ;
- sert le tout en JSON sur `/api/etat`, que la page relit toutes les 5 secondes.

```text
serveur.py               le serveur (un seul fichier, bibliothèque standard)
salle.html               la page (HTML, CSS et JavaScript, sans dépendance externe)
config.exemple.json      modèle de réglages
organisation.exemple.json  modèle d'organisation
agents.exemple.json      modèle de retouches par agent
prompts/                 prompts prêts à l'emploi
exemples/agents/         définitions d'agents pour .claude/agents/
demo/demo.py             démonstration avec une équipe fictive
docs/captures/           captures d'écran
tests/                   tests automatiques (python -m unittest discover -s tests)
```

## Questions fréquentes

- **La salle est vide.** Lancez une tâche avec des sous-agents dans Claude Code, ou choisissez « Depuis le début »
  en haut à droite. Si Claude Code range ses fichiers ailleurs, réglez `claude.dossier` ou la variable `CLAUDE_CONFIG_DIR`.
- **Le chat dit « Claude Code est introuvable ».** Vérifiez que `claude --version` marche dans un terminal, ou
  indiquez le chemin complet dans `chat.claude`.
- **Le chat refuse d'agir.** En mode `acceptEdits`, Claude ne peut pas lancer de commandes non autorisées. Ajoutez-les
  aux autorisations de Claude Code (`/permissions`) ou passez en mode `auto`.
- **Le port 8765 est pris.** Changez `port` dans `config.json`, ou lancez `python serveur.py --port 8780`.

## Contribuer

Les propositions sont les bienvenues (issues et pull requests). Gardez l'esprit du projet : bibliothèque standard
seulement, un seul fichier serveur, une seule page sans dépendance. Lancez les tests avant de proposer un changement :

```sh
python -m unittest discover -s tests
```

## Licence

[MIT](LICENSE) : libre d'utiliser, de modifier et de redistribuer.

---

## English summary

**Agent Room for Claude**: a local dashboard that shows Claude Code and its subagents at work as a team in an office,
with a built-in chat to talk to Claude.

1. Install Python 3.9+ and Claude Code.
2. Run `lancer.cmd` (Windows) or `./lancer.sh` (macOS/Linux).
3. Open <http://127.0.0.1:8765/>.

It works with no setup: it reads `~/.claude/projects` and finds every session and subagent by itself.
To customise it, copy `config.exemple.json` to `config.json` and `organisation.exemple.json` to `organisation.json`.

The chat runs `claude -p` with your own account. It is limited to this computer by default; see `chat.reseaux_autorises`.

The interface is in French. Agent roles are detected from both « Tu es… » and "You are…" prompts.
Ready-made prompts are in [`prompts/`](prompts/), and agent definitions in [`exemples/agents/`](exemples/agents/).
To try it with a fictional team, run `python demo/demo.py`.
