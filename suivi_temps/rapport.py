"""Rapport HTML (rapports/rapport_….html) et CSV des heures par projet et par jour.

  pythonw -m suivi_temps.rapport                          aujourd'hui
  pythonw -m suivi_temps.rapport --periode Semaine        Aujourdhui, Hier, Semaine, SemainePrecedente, Mois, MoisPrecedent
  pythonw -m suivi_temps.rapport --debut 2026-12-01 --fin 2026-12-05
"""
from __future__ import annotations

import argparse
import csv
import os
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

from . import commun as c

PERIODES = ['Aujourdhui', 'Hier', 'Semaine', 'SemainePrecedente', 'Mois', 'MoisPrecedent']
JOURS = ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche']
MOIS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août',
        'septembre', 'octobre', 'novembre', 'décembre']


def bornes(periode: str, aujourd_hui: date | None = None) -> tuple[date, date]:
    a = aujourd_hui or date.today()
    lundi = a - timedelta(days=a.weekday())
    if periode == 'Hier':
        return a - timedelta(days=1), a - timedelta(days=1)
    if periode == 'Semaine':
        return lundi, a
    if periode == 'SemainePrecedente':
        return lundi - timedelta(days=7), lundi - timedelta(days=1)
    if periode == 'Mois':
        return a.replace(day=1), a
    if periode == 'MoisPrecedent':
        fin = a.replace(day=1) - timedelta(days=1)
        return fin.replace(day=1), fin
    return a, a


def jour_long(d: date, annee: bool = True) -> str:
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}" + (f' {d.year}' if annee else '')


def jour_court(d: date) -> str:
    return f"{JOURS[d.weekday()][:3]}. {d:%d.%m}"


def libelle_periode(debut: date, fin: date) -> str:
    if debut == fin:
        return jour_long(debut)
    courts = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.']
    return f"{debut.day} {courts[debut.month - 1]} – {fin.day} {courts[fin.month - 1]} {fin.year}"


def heures(s: float) -> str:
    return f'{s / 3600:.2f}'


def pct(x: float) -> str:
    return f'{x:.3f}'.rstrip('0').rstrip('.')


STYLE = """
/* Charte Triform (triform-ea.ch) : vert #85BD3F, bleu #0E4582 / #0A315D, gris #95999B, fond #F6F6F6, texte #121212, Montserrat */
.viz-root{color-scheme:light;
 --vert:#85bd3f;--vert-fonce:#6f9e35;--vert-tres-fonce:#4f7126;--bleu:#0e4582;--bleu-fonce:#0a315d;
 --fond:#f6f6f6;--carte:#ffffff;--ligne:#e4e4e4;--gris:#95999b;--texte:#121212;--texte-2:#5f6366;
 /* Projets : vert Triform en tête, puis teintes validées (daltonisme, écart de luminosité) */
 --s1:#85bd3f;--s2:#2f6db3;--s3:#f47230;--s4:#8e6bd9;--s5:#00a3c4;--s6:#d14d8c;--s7:#f2a600;--autre:#c4c7c9;--pause:#9fb3c8}
body{margin:0;background:#f6f6f6}
.viz-root{color:var(--texte);font:14px/1.5 Montserrat,"Segoe UI",system-ui,sans-serif;min-height:100vh}
.entete{background:var(--bleu);color:#fff;padding:22px 40px 20px;border-bottom:5px solid var(--vert)}
.entete .marque{font-size:11px;letter-spacing:.18em;text-transform:uppercase;color:#cfe3b4;font-weight:600}
.entete h1{font-size:26px;margin:4px 0 2px;font-weight:700;letter-spacing:-.01em}
.entete .sub{color:#d6e0ec;margin:0;font-size:13px}
.contenu{padding:26px 40px 48px;max-width:1080px}
h2{font-size:15px;margin:34px 0 12px;font-weight:700;color:var(--bleu);text-transform:uppercase;letter-spacing:.06em;
 padding-left:10px;border-left:4px solid var(--vert)}
.sub{color:var(--texte-2)}
.tuiles{display:flex;gap:14px;flex-wrap:wrap}
.tuile{background:var(--carte);border-radius:6px;padding:14px 20px 12px;min-width:150px;border-top:4px solid var(--vert);box-shadow:0 1px 2px rgba(0,0,0,.06)}
.tuile.secondaire{border-top-color:var(--gris)}
.tuile b{display:block;font-size:26px;font-weight:700;color:var(--bleu-fonce);font-variant-numeric:tabular-nums}
.tuile span{color:var(--texte-2);font-size:12px}
table{border-collapse:collapse;width:100%;background:var(--carte);border-radius:6px;overflow:hidden;box-shadow:0 1px 2px rgba(0,0,0,.06)}
th,td{text-align:left;padding:7px 12px;border-bottom:1px solid var(--ligne);vertical-align:middle}
tr:last-child td{border-bottom:none}
th{color:var(--gris);font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.06em;background:#fbfbfb}
tbody tr:hover td,tr:hover td{background:#f3f8ec}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
tr.total td{font-weight:700;background:#f1f4f8;color:var(--bleu-fonce)}
.barre{height:12px;border-radius:0 4px 4px 0;min-width:2px}
.pastille{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:9px;vertical-align:-1px}
.frise{position:relative;height:28px;background:var(--carte);border-radius:4px;margin:5px 0 2px;box-shadow:inset 0 0 0 1px var(--ligne)}
.frise div{position:absolute;top:3px;bottom:3px;box-shadow:inset -2px 0 0 var(--carte)}
.frise div:hover{filter:brightness(.88)}
.graduation{position:relative;height:16px;color:var(--gris);font-size:11px}
.graduation span{position:absolute;transform:translateX(-50%)}
.jour{margin-bottom:16px} .jour .titre{display:flex;justify-content:space-between;font-size:13px}
.jour .titre b{color:var(--bleu-fonce)} .jour .titre b::first-letter{text-transform:uppercase} .jour .titre span{color:var(--texte-2)}
.legende{display:flex;flex-wrap:wrap;gap:4px 18px;margin:4px 0 14px;font-size:13px}
.s1{background:var(--s1)}.s2{background:var(--s2)}.s3{background:var(--s3)}.s4{background:var(--s4)}.s5{background:var(--s5)}.s6{background:var(--s6)}.s7{background:var(--s7)}.autre{background:var(--autre)}.pause{background:var(--pause)}
td.titre{max-width:620px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.note{color:var(--texte-2);font-size:12px;max-width:900px;margin:-4px 0 12px}
code{background:#eef3e6;color:var(--vert-tres-fonce);padding:1px 5px;border-radius:3px}
details{background:var(--carte);border-radius:6px;margin:6px 0;box-shadow:0 1px 2px rgba(0,0,0,.06)}
details summary{padding:9px 12px;cursor:pointer;font-weight:600}
details summary:hover{color:var(--vert-tres-fonce)}
details table{box-shadow:none;border-top:1px solid var(--ligne);border-radius:0}
.pied{color:var(--gris);font-size:11px;margin-top:40px}
"""


def somme(echantillons) -> float:
    return sum(e.duree for e in echantillons)


def generer(debut: date, fin: date, seuil_inactif: int = c.SEUIL_INACTIF) -> Path:
    ech = c.lire_echantillons(debut, fin, c.Classement(), seuil_inactif)
    t = c.totaux(ech)
    par_projet = c.trier_projets(t.par_projet)
    jours: dict[date, list] = {}
    for e in ech:
        jours.setdefault(e.jour, []).append(e)
    jours = dict(sorted(jours.items()))
    parts_pause = c.repartir_pauses(ech)   # {jour: {projet: part des pauses du jour}}

    def avec_pauses(j, p):
        """Durée du projet ce jour-là, sa part des pauses comprise."""
        travail = 0 if p == c.CATEGORIE_PAUSE else sum(e.duree for e in jours[j] if e.projet == p)
        return travail + parts_pause[j].get(p, 0)

    # Heures à saisir : par jour et par activité, pauses comprises, en dixièmes d'heure
    a_saisir = {j: c.heures_dixiemes({p: v for p, _ in par_projet if (v := avec_pauses(j, p))}) for j in jours}

    # Couleurs : les 7 premiers projets ont une teinte fixe, le reste est regroupé en « Autres »
    couleur = {}
    for p, _ in par_projet:
        if len(couleur) < 7 and c.rang_categorie(p) == 0:
            couleur[p] = f's{len(couleur) + 1}'

    def coul(p):
        return 'pause' if p == c.CATEGORIE_PAUSE else couleur.get(p, 'autre')

    h: list[str] = []
    add = h.append
    lib = libelle_periode(debut, fin)
    add(f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">
<title>Temps par projet – {escape(lib)}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>{STYLE}</style></head><body><div class="viz-root">
<div class="entete"><div class="marque">Triform · Suivi du temps</div><h1>Temps par projet</h1>
<p class="sub">{escape(lib)} · généré le {datetime.now():%d.%m.%Y à %H:%M} · absence au-delà de {seuil_inactif // 60} min sans clavier ni souris</p></div>
<div class="contenu">""")

    if not ech:
        add('<p>Aucune activité enregistrée sur cette période.</p>')
    else:
        total = t.total
        sans = t.par_projet.get(c.SANS_PROJET, 0)
        add('<div class="tuiles">')
        add(f"<div class='tuile'><b>{c.format_duree(total)}</b><span>temps actif total</span></div>")
        if t.hors_pc:
            add(f"<div class='tuile'><b>{c.format_duree(t.hors_pc)}</b><span>dont discussions, réunions, téléphone</span></div>")
        if t.pauses:
            add(f"<div class='tuile secondaire'><b>{c.format_duree(t.pauses)}</b><span>dont pauses et toilettes</span></div>")
        if len(jours) > 1:
            add(f"<div class='tuile'><b>{c.format_duree(total / len(jours))}</b><span>moyenne sur {len(jours)} jours</span></div>")
        add(f"<div class='tuile'><b>{sum(1 for p, _ in par_projet if c.rang_categorie(p) == 0)}</b><span>projets</span></div>")
        add(f"<div class='tuile secondaire'><b>{round(100 * sans / total)} %</b><span>sans projet identifié</span></div></div>")

        # --- Heures à saisir ---
        add("<h2>Heures à saisir</h2><p class='note'>En heures décimales, " + ("pauses et toilettes comprises, " if t.pauses else '')
            + "arrondies au dixième (6 min) de sorte que la somme des activités corresponde au total du jour.</p>")
        plusieurs = len(jours) > 1
        add('<table><tr><th>Activité</th>' + ''.join(f"<th class='n'>{jour_court(j)}</th>" for j in jours)
            + ('<th class="n">Total</th>' if plusieurs else '') + '</tr>')
        for p, _ in par_projet:
            valeurs = [a_saisir[j].get(p) for j in jours]
            if all(v is None for v in valeurs):
                continue
            add(f"<tr><td><span class='pastille {coul(p)}'></span>{escape(p)}</td>"
                + ''.join(f"<td class='n'>{'' if v is None else f'{v:.1f}'}</td>" for v in valeurs)
                + (f"<td class='n'><b>{sum(v or 0 for v in valeurs):.1f}</b></td>" if plusieurs else '') + '</tr>')
        sommes = [sum(d.values()) for d in a_saisir.values()]
        add('<tr class="total"><td>Total</td>' + ''.join(f"<td class='n'>{v:.1f}</td>" for v in sommes)
            + (f"<td class='n'>{sum(sommes):.1f}</td>" if plusieurs else '') + '</tr></table>')

        # --- Répartition par projet ---
        maxi = max(s for _, s in par_projet)
        add('<h2>Répartition par projet</h2><table><tr><th>Projet</th><th class="n">Durée</th><th class="n">Heures</th><th class="n">Part</th><th style="width:40%"></th></tr>')
        for p, s in par_projet:
            k, pc = coul(p), round(100 * s / total)
            add(f"<tr title='{escape(p)} : {c.format_duree(s)} ({pc} %)'><td><span class='pastille {k}'></span>{escape(p)}</td>"
                f"<td class='n'>{c.format_duree(s)}</td><td class='n'>{heures(s)}</td><td class='n'>{pc} %</td>"
                f"<td><div class='barre {k}' style='width:{100 * s / maxi:.1f}%'></div></td></tr>")
        add('</table>')

        # --- Pauses et toilettes réparties sur les activités ---
        if t.pauses:
            add("<h2>Pauses réparties sur les activités</h2><p class='note'>Les pauses et toilettes de chaque jour sont réparties sur les activités "
                "du même jour, en proportion de leur durée. Le total ne change pas.</p>")
            add('<table><tr><th>Activité</th><th class="n">Durée</th><th class="n">Part des pauses</th><th class="n">Avec pauses</th><th class="n">Heures</th></tr>')
            for p, s in par_projet:
                part = sum(d.get(p, 0) for d in parts_pause.values())
                if p == c.CATEGORIE_PAUSE:
                    if not part:
                        continue
                    nom_p, s = 'Pauses non réparties (jour sans autre activité)', 0
                else:
                    nom_p = p
                add(f"<tr><td><span class='pastille {coul(p)}'></span>{escape(nom_p)}</td><td class='n'>{c.format_duree(s)}</td>"
                    f"<td class='n'>+ {c.format_duree(part)}</td><td class='n'><b>{c.format_duree(s + part)}</b></td><td class='n'>{heures(s + part)}</td></tr>")
            add(f"<tr class='total'><td>Total</td><td class='n'>{c.format_duree(total - t.pauses)}</td><td class='n'>+ {c.format_duree(t.pauses)}</td>"
                f"<td class='n'>{c.format_duree(total)}</td><td class='n'>{heures(total)}</td></tr></table>")
            if len(jours) > 1:
                add("<details><summary>Par jour, pauses comprises</summary><table><tr><th>Activité</th>"
                    + ''.join(f"<th class='n'>{jour_court(j)}</th>" for j in jours) + '<th class="n">Total</th></tr>')
                for p, _ in par_projet:
                    valeurs = [avec_pauses(j, p) for j in jours]
                    if sum(valeurs):
                        add(f"<tr><td><span class='pastille {coul(p)}'></span>{escape(p)}</td>"
                            + ''.join(f"<td class='n'>{c.format_duree(v) if v else ''}</td>" for v in valeurs)
                            + f"<td class='n'><b>{c.format_duree(sum(valeurs))}</b></td></tr>")
                add('<tr class="total"><td>Total</td>' + ''.join(f"<td class='n'>{c.format_duree(somme(l))}</td>" for l in jours.values())
                    + f"<td class='n'>{c.format_duree(total)}</td></tr></table></details>")

        # --- Projets × jours ---
        if len(jours) > 1:
            add('<h2>Par jour</h2><table><tr><th>Projet</th>' + ''.join(f"<th class='n'>{jour_court(j)}</th>" for j in jours) + '<th class="n">Total</th></tr>')
            for p, s in par_projet:
                cellules = ''
                for liste in jours.values():
                    sj = sum(e.duree for e in liste if e.projet == p)
                    cellules += f"<td class='n'>{c.format_duree(sj) if sj else ''}</td>"
                add(f"<tr><td><span class='pastille {coul(p)}'></span>{escape(p)}</td>{cellules}<td class='n'><b>{c.format_duree(s)}</b></td></tr>")
            add('<tr class="total"><td>Total</td>' + ''.join(f"<td class='n'>{c.format_duree(somme(l))}</td>" for l in jours.values())
                + f"<td class='n'><b>{c.format_duree(total)}</b></td></tr></table>")

        # --- Frises ---
        heures_j = [e.instant.hour + e.instant.minute / 60 + e.instant.second / 3600 for e in ech]
        h_min = max(0, int(min(heures_j)))
        h_max = min(24, -int(-max(heures_j) // 1))
        if h_max - h_min < 4:
            h_max = min(24, h_min + 4)
        plage = (h_max - h_min) * 3600
        add('<h2>Déroulé de la journée</h2><div class="legende">')
        for p, _ in par_projet:
            if p in couleur:
                add(f"<span><span class='pastille {couleur[p]}'></span>{escape(p)}</span>")
        add("<span><span class='pastille pause'></span>Pauses</span><span><span class='pastille autre'></span>Autres projets et sans projet</span></div>")
        for j, liste in jours.items():
            add(f"<div class='jour'><div class='titre'><b>{jour_long(j, False)}</b><span>{c.format_duree(somme(liste))} actif · "
                f"de {liste[0].instant:%H:%M} à {liste[-1].instant:%H:%M}</span></div><div class='frise'>")
            segments = []   # échantillons consécutifs d'un même projet fusionnés
            for e in liste:
                fin_s = e.instant.hour * 3600 + e.instant.minute * 60 + e.instant.second
                deb_s = fin_s - e.duree
                if segments and segments[-1][0] == e.projet and deb_s - segments[-1][2] < 60:
                    segments[-1][2] = fin_s
                    segments[-1][3] += e.duree
                else:
                    segments.append([e.projet, deb_s, fin_s, e.duree])
            for p, d, f, s in segments:
                g = 100 * (d - h_min * 3600) / plage
                w = max(0.15, 100 * (f - d) / plage)
                hd = f'{int(d // 3600):02d}:{int(d % 3600 // 60):02d}'
                hf = f'{int(f // 3600):02d}:{int(f % 3600 // 60):02d}'
                add(f"<div class='{coul(p)}' style='left:{pct(g)}%;width:{pct(w)}%' title='{escape(p)}&#10;{hd} – {hf} ({c.format_duree(s)})'></div>")
            add('</div><div class="graduation">')
            for hh in range(h_min, h_max + 1, 2):
                add(f"<span style='left:{pct(100 * (hh - h_min) * 3600 / plage)}%'>{hh}h</span>")
            add('</div></div>')

        # --- Temps sans projet identifié ---
        sp = [e for e in ech if e.projet == c.SANS_PROJET]
        if sp:
            add("<h2>Temps sans projet identifié</h2><p class='note'>Ce temps n'a pas pu être rattaché à un projet : la fenêtre ne contenait ni numéro de mandat ni mot-clé connu, "
                "et aucun projet n'était choisi dans l'icône. Pour le récupérer : choisir le projet dans l'icône pendant le travail, ou ajouter une règle dans "
                "<code>regles.csv</code> (le rapport est alors recalculé sur tout l'historique).</p>")
            add('<table><tr><th>Catégorie</th><th class="n">Durée</th></tr>')
            par_cat: dict[str, float] = {}
            for e in sp:
                par_cat[e.tache] = par_cat.get(e.tache, 0) + e.duree
            for cat, s in sorted(par_cat.items(), key=lambda kv: -kv[1]):
                add(f"<tr><td>{escape(cat)}</td><td class='n'>{c.format_duree(s)}</td></tr>")
            add('</table>')
            add('<details><summary>Fenêtres concernées (les 40 plus longues)</summary><table><tr><th class="n">Durée</th><th>Processus</th><th>Titre de la fenêtre</th></tr>')
            par_fen: dict[tuple, float] = {}
            for e in sp:
                par_fen[(e.processus, e.titre)] = par_fen.get((e.processus, e.titre), 0) + e.duree
            for (pr, ti), s in sorted(par_fen.items(), key=lambda kv: -kv[1])[:40]:
                add(f"<tr><td class='n'>{c.format_duree(s)}</td><td>{escape(pr)}</td><td class='titre' title='{escape(ti)}'>{escape(ti)}</td></tr>")
            add('</table></details>')

        # --- Détail par projet ---
        add("<h2>Détail par projet</h2><p class='note'>Les fenêtres et discussions qui ont le plus compté dans chaque projet, pour vérifier que le classement est juste.</p>")
        for p, s in par_projet:
            if p == c.SANS_PROJET:
                continue
            add(f"<details><summary><span class='pastille {coul(p)}'></span>{escape(p)} — {c.format_duree(s)}</summary><table>")
            par_titre: dict[str, list] = {}
            for e in ech:
                if e.projet == p:
                    x = par_titre.setdefault(e.titre, [e.processus, 0])
                    x[1] += e.duree
            for ti, (pr, st) in sorted(par_titre.items(), key=lambda kv: -kv[1][1])[:10]:
                add(f"<tr><td class='n'>{c.format_duree(st)}</td><td>{escape(pr)}</td><td class='titre' title='{escape(ti)}'>{escape(ti)}</td></tr>")
            add('</table></details>')

    add("<p class='pied'>Relevé automatique de la fenêtre active toutes les 10 s, projets choisis dans l'icône et discussions saisies à la main. Règles de classement : regles.csv.</p>")
    add('</div></div></body></html>')

    c.RAPPORTS.mkdir(parents=True, exist_ok=True)
    nom = f'{debut:%Y-%m-%d}' if debut == fin else f'{debut:%Y-%m-%d}_{fin:%Y-%m-%d}'
    chemin = c.RAPPORTS / f'rapport_{nom}.html'
    chemin.write_text('\n'.join(h), encoding='utf-8-sig')

    # Récapitulatif CSV (projet × jour, heures décimales) pour la saisie des heures
    if ech:
        with open(c.RAPPORTS / f'recap_{nom}.csv', 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.writer(f, delimiter=';', lineterminator='\r\n')
            w.writerow(['Jour', 'Projet', 'Heures', 'Heures_avec_pauses', 'Heures_a_saisir'])
            for j, liste in jours.items():
                par: dict[str, float] = {}
                for e in liste:
                    par[e.projet] = par.get(e.projet, 0) + e.duree
                for p, s in par.items():
                    w.writerow([f'{j:%Y-%m-%d}', p, heures(s).replace('.', ','), heures(avec_pauses(j, p)).replace('.', ','),
                                f'{a_saisir[j].get(p, 0):.1f}'.replace('.', ',')])
    return chemin


def main(argv: list[str] | None = None) -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--periode', choices=PERIODES, default='Aujourdhui')
    a.add_argument('--debut', type=date.fromisoformat)
    a.add_argument('--fin', type=date.fromisoformat)
    a.add_argument('--seuil-inactif', type=int, default=c.SEUIL_INACTIF)
    a.add_argument('--sans-ouvrir', action='store_true')
    args = a.parse_args(argv)
    debut, fin = (args.debut, args.fin or args.debut) if args.debut else bornes(args.periode)
    chemin = generer(debut, fin, args.seuil_inactif)
    print(f'Rapport : {chemin}')
    if not args.sans_ouvrir:
        os.startfile(chemin)


if __name__ == '__main__':
    main()
