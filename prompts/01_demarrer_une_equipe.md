# Démarrer une équipe d'agents

À coller dans Claude Code, ouvert dans le dossier de votre projet.

```text
Tu es le chef de projet. Objectif : <décrivez le résultat voulu, en quelques phrases>.

1. Lis CLAUDE.md et le code utile, puis découpe le travail en tâches indépendantes
   (chaque tâche touche des fichiers différents, pour éviter les conflits).
2. Montre-moi le découpage en une liste courte (tâche, pôle, fichiers touchés) et attends mon accord.
3. Ensuite, pour chaque tâche :
   - crée une copie git : git worktree add -b agent/<nom> <dossier des copies>/<nom>
   - lance un sous-agent en parallèle, avec une description qui commence par le pôle
     (« Interface : … », « Cœur : … », « Tests : … », « Docs : … »)
   - donne-lui une consigne qui commence par « Tu es le/la <rôle> de l'équipe », qui cite sa copie git,
     ce qu'il doit faire, comment vérifier son travail, et lui demande de commiter dans sa branche
     puis de finir par un rapport court.
4. Pas plus de <4> agents en même temps.
5. Quand un agent a fini, fais relire son travail par un agent relecteur (lecture seule),
   renvoie-lui les corrections, puis fusionne sa branche quand tout est vert.
6. À la fin, résume-moi ce qui a été fait, ce qui reste, et comment tester.

Ne fais jamais d'achat, de compte ni de publication sans mon accord.
```

Pendant ce temps, ouvrez la Salle des agents : chaque agent apparaît à son bureau, dans son pôle.
