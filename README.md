# Suivi du temps de travail

Savoir combien de temps passe sur quel projet, à partir de l'activité de l'ordinateur,
avec une icône près de l'horloge pour choisir le projet en cours et noter les discussions
avec les collègues. PowerShell 5.1 seulement : rien à installer, pas besoin de droits admin.
Aux couleurs de la charte Triform (vert `#85BD3F`, bleu `#0E4582`).

## Installation

```powershell
.\Installer.ps1
```

Crée le démarrage automatique à l'ouverture de session et le dossier **Suivi du temps** du
menu Démarrer (rapports, règles, icône). `.\Installer.ps1 -Desinstaller` arrête tout et retire
les raccourcis ; les relevés restent.

## Utilisation

L'icône près de l'horloge change de couleur selon l'état :

| Couleur | État |
|---|---|
| Bleu | classement automatique d'après la fenêtre active |
| Vert | projet choisi à la main : tout le temps actif va à ce projet |
| Orange | discussion / réunion en cours |

- **Clic gauche** : fenêtre du jour (temps par projet, en direct) et choix du projet en cours.
- **Clic droit > Je travaille sur ▸** : changer de projet en un clic, ou revenir à l'automatique.
- **Retour après 5 min d'absence** : une fenêtre demande ce que c'était.
  *Discussion avec un collègue*, *Réunion*, *Téléphone* comptent sur le projet choisi ;
  *Pause* et *Toilettes* comptent dans le temps de travail, sur une ligne « Pauses » à part ;
  *Personnel* ne compte pas. *Ignorer* laisse le temps à la fenêtre ouverte.
- **Rapports** (menu Démarrer ou clic droit) : page HTML par projet, par jour, déroulé de la
  journée, temps sans projet identifié, et un CSV des heures par projet et par jour.

## Fichiers

| Fichier | Rôle |
|---|---|
| `Suivi-Activite.ps1` | enregistre toutes les 10 s la fenêtre active et l'inactivité (`donnees\AAAA-MM-JJ.csv`) |
| `Suivi-Direct.ps1` | icône, fenêtre du jour, choix du projet, discussions, retour d'absence |
| `Rapport-Activite.ps1` | rapport HTML + CSV (`-Periode Aujourdhui, Hier, Semaine, SemainePrecedente, Mois, MoisPrecedent` ou `-Debut/-Fin`) |
| `Commun.ps1` | classement partagé : règles, projets choisis, saisies manuelles |
| `regles.csv` | règles fenêtre → projet (expressions régulières, première qui correspond, dates `Du`/`Au` facultatives) |
| `Installer.ps1` | démarrage automatique et raccourcis |

Les relevés (`donnees\`) et les rapports (`rapports\`) restent sur le poste et ne sont pas versionnés.

## Règles de classement

Une ligne par règle dans `regles.csv` : `Tache;Motif;Champ;Du;Au`. Le motif est une expression
régulière insensible à la casse, appliquée au titre de la fenêtre, au processus ou aux deux.
`Mandat $1` reprend le numéro capturé. Les règles s'appliquent au moment du rapport :
en modifier une reclasse tout l'historique. Ordre de priorité : saisie manuelle (discussion,
pause…) > projet choisi dans l'icône > règles.

## Points techniques

- Les `.ps1` doivent rester en **UTF-8 avec BOM** (accents sous PowerShell 5.1).
- PowerShell ignore la casse des noms de variables : `$fin` écrase un paramètre `$Fin`.
