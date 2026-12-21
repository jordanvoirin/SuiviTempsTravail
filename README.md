# Suivi du temps de travail

Savoir combien de temps passe sur quel projet, à partir de l'activité de l'ordinateur,
avec une icône près de l'horloge pour choisir le projet en cours et noter les discussions
avec les collègues. Python 3 + PyQt5, sans droits admin. Aux couleurs de la charte Triform
(vert `#85BD3F`, bleu `#0E4582`).

## Installation

Python 3.10+ avec PyQt5, psutil, pywin32 et regex (tous fournis par Anaconda) :

```powershell
python -m pip install -r requirements.txt   # inutile avec Anaconda
python -m suivi_temps.installer
```

Crée le démarrage automatique à l'ouverture de session et le dossier **Suivi du temps** du
menu Démarrer (rapports, règles, icône), puis démarre le suivi.
`python -m suivi_temps.installer --desinstaller` arrête tout et retire les raccourcis ; les relevés restent.

## Version exe (pour les collègues)

`.\construire-exe.ps1` produit `dist\SuiviTemps.exe` (un seul fichier, ~40 Mo, rien d'autre à installer).
Chez le collègue, un double-clic suffit, sans droits admin :

- l'exe se copie dans `%LOCALAPPDATA%\Programs\SuiviTemps`, crée le démarrage automatique et le
  menu Démarrer **Suivi du temps** (avec « Désinstaller »), puis ouvre la fenêtre du jour ;
- ses relevés, rapports et règles sont dans `%APPDATA%\SuiviTemps`, propres à chacun et jamais envoyés ;
- il part de règles génériques (`suivi_temps\regles-defaut.csv` : numéro de mandat à 6 chiffres,
  FileMaker = Admin, outils) que chacun complète dans **Règles de classement** ;
- pour mettre à jour, relancer le nouvel exe : il remplace l'ancien.

L'exe n'est pas signé : au premier lancement d'un fichier reçu par Teams ou un navigateur,
Windows peut afficher « Windows a protégé votre ordinateur » → *Informations complémentaires* → *Exécuter quand même*.

## Utilisation

L'icône près de l'horloge change de couleur selon l'état :

| Couleur | État |
|---|---|
| Bleu | classement automatique d'après la fenêtre active |
| Vert | projet choisi à la main : tout le temps actif va à ce projet |
| Orange | discussion / réunion en cours |
| Gris (symbole pause) | suivi en pause : rien n'est compté |

- **Clic gauche** : fenêtre du jour (temps par projet, en direct) et choix du projet en cours.
- **Clic droit > Je travaille sur ▸** : changer de projet en un clic, ou revenir à l'automatique.
  *Changer depuis…* (ou *Depuis…* dans la fenêtre du jour) répare un changement oublié : « j'aurais dû
  passer à B à 13:30 » → le temps depuis 13:30 va à B, qui devient le projet en cours.
- **Mettre le suivi en pause** (clic droit ou fenêtre du jour) : rien n'est compté, ni projet ni pauses,
  jusqu'à *Reprendre le suivi*. Une discussion en cours est terminée à ce moment-là. Pas de fenêtre
  « De retour ? » pendant la pause ; rappel au bout de 2 h puis toutes les heures ; une pause oubliée
  le soir est close à minuit. La pause est enregistrée comme une saisie « Hors suivi », modifiable après coup.
- **Retour après 5 min d'absence** : une fenêtre demande ce que c'était.
  *Discussion avec un collègue*, *Réunion*, *Téléphone* comptent sur le projet choisi ;
  *Pause* et *Toilettes* comptent dans le temps de travail, sur une ligne « Pauses » à part ;
  *Personnel* ne compte pas. *Ignorer* laisse le temps à la fenêtre ouverte.
- **Annuler** (clic droit) : *Annuler la discussion en cours* (démarrée par erreur, rien n'est compté) ;
  *Annuler la dernière saisie* (mauvais clic dans « De retour ? », discussion mal saisie).
- **Corriger la journée…** (clic droit, ou *Corriger…* dans la fenêtre du jour), pour aujourd'hui ou un jour passé :
  - *Déroulé* : la journée par plages ; sélectionner une ou plusieurs plages puis *Réattribuer…* les met
    sur un autre projet (oubli de changement, erreur de classement) ;
    *Supprimer la tranche…* ne compte plus du tout ce temps (PC resté allumé, pause oubliée) : la tranche
    devient une saisie « Hors suivi », à supprimer dans *Discussions et pauses* pour rétablir le temps ;
  - *Discussions et pauses* : modifier (projet, nature, note, début, fin ou durée) ou supprimer n'importe
    quelle saisie, en ajouter une ; par ex. renommer « 112110 » en « Mandat 112110 » ;
  - *Corrections* : les plages réattribuées ; en supprimer une rétablit le classement d'origine ;
  - *Totaux* : le temps par projet du jour, recalculé après chaque modification.
  Les relevés ne sont jamais modifiés : les corrections sont dans `donnees\corrections.csv`.
- **Saisir une discussion** : début, fin et durée se règlent l'un par l'autre ; *Saisir une discussion
  passée* permet de choisir le jour ; une discussion qui passe minuit peut être terminée.
- **Rapports** (menu Démarrer, clic droit, ou *Rapport…* dans la fenêtre du jour pour choisir le jour
  ou une période) : page HTML par projet, par jour, déroulé de la
  journée, temps sans projet identifié, et un CSV des heures par projet et par jour.
  *Pauses réparties sur les activités* : les pauses et toilettes d'un jour sont ajoutées aux activités du
  même jour (temps sans projet compris), en proportion de leur durée. Dans le CSV, c'est la colonne
  `Heures_avec_pauses` ; ne pas l'additionner à `Heures`.
  *Heures à saisir* : par jour et par activité, en heures décimales (5.4), pauses comprises, arrondies au
  dixième de sorte que la somme du jour tombe juste (colonne `Heures_a_saisir` du CSV).

## Modules

| Module | Rôle |
|---|---|
| `suivi_temps.enregistreur` | enregistre toutes les 10 s la fenêtre active et l'inactivité (`donnees\AAAA-MM-JJ.csv`) |
| `suivi_temps.icone` | icône, fenêtre du jour, choix du projet, discussions, retour d'absence ; lance l'enregistreur |
| `suivi_temps.rapport` | rapport HTML + CSV (`--periode Aujourdhui, Hier, Semaine, SemainePrecedente, Mois, MoisPrecedent` ou `--debut/--fin`) |
| `suivi_temps.commun` | classement partagé : règles, projets choisis, saisies manuelles |
| `suivi_temps.win32` | fenêtre au premier plan, inactivité, instance unique |
| `suivi_temps.installer` | démarrage automatique et raccourcis |
| `regles.csv` | règles fenêtre → projet (expressions régulières, première qui correspond, dates `Du`/`Au` facultatives) |

Les relevés (`donnees\`) et les rapports (`rapports\`) restent sur le poste et ne sont pas versionnés.
Ils ont le même format que la première version PowerShell (dans l'historique Git) : l'historique est repris tel quel.

## Règles de classement

Une ligne par règle dans `regles.csv` : `Tache;Motif;Champ;Du;Au`. Le motif est une expression
régulière insensible à la casse (module `regex`, compatible avec la syntaxe .NET), appliquée au
titre de la fenêtre, au processus ou aux deux. `Mandat $1` reprend le numéro capturé. Les règles
s'appliquent au moment du rapport : en modifier une reclasse tout l'historique. Ordre de priorité :
saisie manuelle (discussion, pause, suivi en pause…) > correction (*Corriger la journée*, la plus
récente l'emporte) > projet choisi dans l'icône > règles.

## Tests

```powershell
python -m pytest tests
```
