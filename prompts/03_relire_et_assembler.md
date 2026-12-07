# Relire et assembler le travail des agents

```text
Les agents ont fini. Pour chaque branche agent/* :
1. Lance un agent « Relecture : <nom> » (rôle : relecteur de code, lecture seule) qui cherche les bugs,
   les oublis et les écarts avec CLAUDE.md, avec le fichier et la ligne de chaque problème.
2. Renvoie chaque problème à l'agent auteur, qui corrige dans sa copie.
3. Quand la relecture est propre, fusionne la branche dans <branche principale>, lance les tests,
   et supprime la copie de travail (git worktree remove).
Résume-moi ensuite ce qui a été fusionné, ce qui a été refusé et pourquoi.
```
