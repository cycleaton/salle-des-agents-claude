# Prompts prêts à l'emploi

Ces textes se collent dans Claude Code (terminal, VS Code ou application). Remplacez ce qui est entre `<…>`.
Ils sont écrits pour que la Salle des agents reconnaisse et range bien chaque agent.

| Fichier | À quoi il sert |
|---|---|
| [01_demarrer_une_equipe.md](01_demarrer_une_equipe.md) | Confier un gros travail à Claude, qui le découpe et lance une équipe d'agents en parallèle |
| [02_brief_d_un_agent.md](02_brief_d_un_agent.md) | Modèle de consigne pour un agent (utilisé par Claude, ou par vous) |
| [03_relire_et_assembler.md](03_relire_et_assembler.md) | Quand les agents ont fini : relecture, assemblage, vérification |
| [04_reprendre_le_travail.md](04_reprendre_le_travail.md) | Reprendre le lendemain là où l'équipe s'est arrêtée |
| [CLAUDE.md.exemple](CLAUDE.md.exemple) | Règles à ajouter au CLAUDE.md de votre projet pour un travail en équipe propre |

## Trois règles qui font marcher la salle

1. **Une description courte qui commence par le pôle** : `Interface : bouton de connexion`, `Tests : panier`.
   La description est le texte affiché sur le bureau de l'agent, et les règles d'`organisation.json` s'en servent pour le ranger.
2. **La consigne commence par le rôle** : `Tu es le testeur de l'équipe…` ou `You are the code reviewer…`.
   La salle en tire le rôle affiché sous le nom de l'agent.
3. **Une copie git par agent** (`git worktree`), citée dans la consigne : la salle affiche alors sa branche,
   ses commits et ses fichiers modifiés. Réglez `projet.dossier_copies` dans `config.json`.

Les modèles d'agents de [../exemples/agents](../exemples/agents) se copient dans `.claude/agents/` de votre projet.
