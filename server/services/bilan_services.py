"""Bilan pédagogique trimestriel de l'établissement.

Trois parties, comme le bilan papier des établissements :
  I.1 Évaluations : par classe (regroupées par niveau), inscrits, présents,
      moyens / sous-moyens, taux de réussite par sexe, moyenne générale,
      plus forte / plus faible moyenne, blâmes et avertissements (travail,
      conduite). Tous les chiffres viennent de
      bulletin_services.construire_bulletins (mêmes calculs que les
      bulletins) ; les sanctions de travail sont celles validées en conseil de
      classe, à défaut celles proposées par la moyenne ; celles de conduite
      ne viennent que du conseil.
  I.2 Synthèse pédagogique : par discipline, regroupée par filière (cf.
      Filiere), couverture des heures (dues d'après l'emploi du temps,
      faites = programmées à cette date - absences signalées), couverture
      des programmes et TP (déclarés par les enseignants), réussite des
      élèves (notes) et assiduité des enseignants.
  Analyse : chaque taux est comparé à ce qui est ATTENDU à cette date de
      l'année (part des heures de l'année déjà programmées), plus des points
      de vigilance repérés automatiquement.
Le commentaire des résultats est généré en style courant ou soutenu, en deux
formulations, adaptées au niveau des résultats ; l'avis du chef
d'établissement est saisi par lui (raisons, mesures envisagées).
"""
from collections import defaultdict
from datetime import date, datetime, timedelta

from extensions import db
from models.bilan_models import (
    AbsenceEnseignant, BilanTrimestre, JourNonTravaille, ProgressionPrevue, ProgressionSequence, SanctionConseil,
)
from models.emploi_du_temps_models import Horaire, JOURS_SEMAINE
from models.inscription_models import Inscription
from models.pedagogie_models import Enseignant, Matiere, MatiereClasse
from models.structure_models import AnneeScolaire, Classe, Filiere, Sequence, Trimestre, cle_trimestre, trier_sequences
from services.bulletin_services import BulletinErreur, _t2, classe_label, classe_nom_court, cle_niveau, construire_bulletins
from services.conseil_services import _cle_niveau_texte, _libelle_niveau

# Trimestre sans dates : nombre de semaines de cours retenu pour estimer les
# heures dues (signalé dans les alertes du bilan).
SEMAINES_PAR_TRIMESTRE_DEFAUT = 11

CHAMPS_PROGRESSION = ('lecons', 'lecons_digitalisees', 'tp', 'tp_digitalises')

RAISONS_SUGGEREES = [
    "le faible niveau des élèves admis en classe supérieure sans la moyenne requise",
    "les absences répétées des élèves",
    "le retard dans la couverture des programmes",
    "l'insuffisance des équipements pour les travaux pratiques",
    "le manque de manuels scolaires",
    "le suivi insuffisant des parents",
    "le manque d'engouement des élèves pour les études",
]


class BilanErreur(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


# ---------------------------------------------------------------------------
# Outils
# ---------------------------------------------------------------------------

def _nom(eleve):
    return f"{(eleve.get('nom') or '').upper()} {(eleve.get('prenom') or '').title()}".strip()


def _pct(n, total, decimales=2):
    return round(100 * n / total, decimales) if total else None


def _ratio(n, total):
    return n / total if total else None


def fr(valeur, decimales=2):
    """12.5 -> '12,50' (affichage français)."""
    if valeur is None:
        return '—'
    return f"{valeur:.{decimales}f}".replace('.', ',')


def annee_et_trimestre(etablissement, annee_id, trimestre_id):
    annee = AnneeScolaire.query.filter_by(id=annee_id, etablissement_id=etablissement.id).first() if annee_id else None
    if not annee:
        raise BilanErreur("Année scolaire introuvable", 404)
    trimestres = sorted(Trimestre.query.filter_by(annee_scolaire_id=annee.id).all(), key=cle_trimestre)
    trimestre = next((t for t in trimestres if t.id == trimestre_id), None)
    if trimestre is None:
        raise BilanErreur("Trimestre introuvable pour cette année scolaire", 404)
    return annee, trimestres, trimestre


def trimestre_scope(etablissement_id, trimestre_id):
    """Trimestre de l'établissement (ou None)."""
    return (Trimestre.query.join(AnneeScolaire, AnneeScolaire.id == Trimestre.annee_scolaire_id)
            .filter(Trimestre.id == trimestre_id, AnneeScolaire.etablissement_id == etablissement_id).first())


def periodes(etablissement, annee_id):
    annee = AnneeScolaire.query.filter_by(id=annee_id, etablissement_id=etablissement.id).first() if annee_id else None
    if not annee:
        raise BilanErreur("Année scolaire introuvable", 404)
    trimestres = sorted(Trimestre.query.filter_by(annee_scolaire_id=annee.id).all(), key=cle_trimestre)
    return [{"id": t.id, "libelle": t.libelle, "date_debut": t.date_debut.isoformat() if t.date_debut else None,
             "date_fin": t.date_fin.isoformat() if t.date_fin else None,
             "nb_sequences": len(t.sequences)} for t in trimestres]


def bilan_trimestre(etablissement_id, trimestre_id, creer=False):
    bt = BilanTrimestre.query.filter_by(trimestre_id=trimestre_id).first()
    if bt is None and creer:
        bt = BilanTrimestre(etablissement_id=etablissement_id, trimestre_id=trimestre_id)
        db.session.add(bt)
    return bt


def liens_etablissement(etablissement_id):
    """MatiereClasse de l'établissement, avec classes et matières chargées."""
    liens = (MatiereClasse.query.join(Classe, Classe.id == MatiereClasse.classe_id)
             .filter(Classe.etablissement_id == etablissement_id).all())
    return liens


# ---------------------------------------------------------------------------
# Calendrier et heures dues (emploi du temps)
# ---------------------------------------------------------------------------

def _occurrences(jour, debut, fin, feries):
    """Nombre de jours `jour` (0 = lundi) entre debut et fin inclus, hors jours non travaillés."""
    if not debut or not fin or fin < debut:
        return 0
    d = debut + timedelta(days=(jour - debut.weekday()) % 7)
    n = 0
    while d <= fin:
        if d not in feries:
            n += 1
        d += timedelta(days=7)
    return n


def _duree_heures(creneau):
    if not creneau or not creneau.heure_debut or not creneau.heure_fin:
        return 0
    debut = creneau.heure_debut.hour * 60 + creneau.heure_debut.minute
    fin = creneau.heure_fin.hour * 60 + creneau.heure_fin.minute
    return max(0, fin - debut) / 60


def calendrier(annee, trimestres):
    feries = {j.date for j in JourNonTravaille.query.filter_by(annee_scolaire_id=annee.id).all()}
    complet = bool(trimestres) and all(t.date_debut and t.date_fin for t in trimestres)
    return feries, complet


def heures_par_mc(annee, trimestres, trimestre, mc_ids):
    """({mc: heures dues sur l'année}, {mc: heures programmées jusqu'à la fin
    du trimestre}, {mc: heures par semaine})."""
    feries, _ = calendrier(annee, trimestres)
    index = trimestres.index(trimestre)
    dues, programmees, hebdo = defaultdict(float), defaultdict(float), defaultdict(float)
    if not mc_ids:
        return dues, programmees, hebdo
    horaires = Horaire.query.filter(Horaire.annee_scolaire_id == annee.id,
                                    Horaire.matiere_classe_id.in_(mc_ids)).all()
    for h in horaires:
        duree = _duree_heures(h.creneau)
        if not duree or h.jour_semaine not in JOURS_SEMAINE:
            continue
        jour = JOURS_SEMAINE.index(h.jour_semaine)
        hebdo[h.matiere_classe_id] += duree
        for i, t in enumerate(trimestres):
            if t.date_debut and t.date_fin:
                occ = _occurrences(jour, t.date_debut, t.date_fin, feries)
            else:
                occ = SEMAINES_PAR_TRIMESTRE_DEFAUT
            dues[h.matiere_classe_id] += duree * occ
            if i <= index:
                programmees[h.matiere_classe_id] += duree * occ
    return dues, programmees, hebdo


def borne_fin(trimestre):
    """Dernier jour pris en compte pour les absences et les cumuls."""
    return trimestre.date_fin or date.max


def debut_annee(trimestres):
    return min((t.date_debut for t in trimestres if t.date_debut), default=date.min)


# ---------------------------------------------------------------------------
# I.1 Évaluations
# ---------------------------------------------------------------------------

def _ligne_vide():
    return {k: {'G': 0, 'F': 0} for k in ('inscrits', 'presents', 'moyens')} | {
        'bt': 0, 'avt': 0, 'bc': 0, 'avc': 0, '_moyennes': []}


def _cumuler(cible, source):
    for k in ('inscrits', 'presents', 'moyens'):
        for s in ('G', 'F'):
            cible[k][s] += source[k][s]
    for k in ('bt', 'avt', 'bc', 'avc'):
        cible[k] += source[k]
    cible['_moyennes'].extend(source['_moyennes'])


def _finaliser(ligne, libelle, classe_id=None):
    """Ajoute totaux, sous-moyens, taux, moyenne et extrêmes ; retire les données de travail."""
    out = {'libelle': libelle, 'classe_id': classe_id}
    for k in ('inscrits', 'presents', 'moyens'):
        out[k] = {**ligne[k], 'T': ligne[k]['G'] + ligne[k]['F']}
    out['sous_moyens'] = {s: out['presents'][s] - out['moyens'][s] for s in ('G', 'F', 'T')}
    out['taux'] = {s: _pct(out['moyens'][s], out['presents'][s]) for s in ('G', 'F', 'T')}
    moyennes = ligne['_moyennes']
    valeurs = [m[0] for m in moyennes]
    out['moyenne'] = _t2(sum(valeurs) / len(valeurs)) if valeurs else None
    haut = max(moyennes, key=lambda m: m[0], default=None)
    bas = min(moyennes, key=lambda m: m[0], default=None)
    out['pn'] = haut[0] if haut else None
    out['dn'] = bas[0] if bas else None
    out['pn_eleve'] = {'nom': haut[1], 'classe': haut[2]} if haut else None
    out['dn_eleve'] = {'nom': bas[1], 'classe': bas[2]} if bas else None
    for k in ('bt', 'avt', 'bc', 'avc'):
        out[k] = ligne[k]
    return out


def _classes_avec_eleves(etablissement_id, annee_id):
    ids = {cid for (cid,) in db.session.query(Inscription.classe_id)
           .filter(Inscription.annee_scolaire_id == annee_id).distinct().all()}
    classes = Classe.query.filter(Classe.etablissement_id == etablissement_id, Classe.id.in_(ids)).all() if ids else []
    return sorted(classes, key=lambda c: (cle_niveau(c), classe_label(c).lower()))


def evaluations(etablissement, annee, trimestre):
    """-> (évaluations, résultats par matière-classe, état des sanctions par classe)."""
    classes = _classes_avec_eleves(etablissement.id, annee.id)
    niveaux = {}
    resultats_mc = {}
    sanctions_classes = []
    total = _ligne_vide()
    for classe in classes:
        try:
            data = construire_bulletins(etablissement, classe.id, annee.id, f"tri:{trimestre.id}")
        except BulletinErreur as err:
            raise BilanErreur(err.message, err.status)
        bulletins = data["bulletins"]
        label = classe_nom_court(classe)
        validees = {s.inscription_id: s for s in SanctionConseil.query.filter(
            SanctionConseil.trimestre_id == trimestre.id,
            SanctionConseil.inscription_id.in_([b["inscription_id"] for b in bulletins] or [0])).all()}
        ligne = _ligne_vide()
        for b in bulletins:
            sexe = 'F' if b["eleve"]["sexe"] == 'F' else 'G'
            ligne['inscrits'][sexe] += 1
            moy = b["moyenne"]
            if moy is not None:
                ligne['presents'][sexe] += 1
                ligne['_moyennes'].append((moy, _nom(b["eleve"]), label))
                if moy >= 10:
                    ligne['moyens'][sexe] += 1
            s = validees.get(b["inscription_id"])
            travail = s.travail if s else ('blame' if b["travail"]["blame"] else
                                           'avertissement' if b["travail"]["avertissement"] else None)
            ligne['bt'] += travail == 'blame'
            ligne['avt'] += travail == 'avertissement'
            if s:
                ligne['bc'] += s.conduite == 'blame'
                ligne['avc'] += s.conduite == 'avertissement'
            for g in b["groupes"]:
                for l in g["lignes"]:
                    r = resultats_mc.setdefault(l["matiere_classe_id"], [0, 0])
                    if l["moyenne"] is not None:
                        r[0] += 1
                        r[1] += l["moyenne"] >= 10
        if bulletins:
            sanctions_classes.append({"classe_id": classe.id, "classe": label,
                                      "valide": all(b["inscription_id"] in validees for b in bulletins)})
        cle = _cle_niveau_texte(classe)
        niveau = niveaux.setdefault(cle, {"libelle": _libelle_niveau(classe), "lignes": [], "_total": _ligne_vide()})
        niveau["lignes"].append(_finaliser(ligne, label, classe.id))
        _cumuler(niveau["_total"], ligne)
        _cumuler(total, ligne)

    blocs = []
    for n in niveaux.values():
        blocs.append({"libelle": n["libelle"], "lignes": n["lignes"],
                      "total": _finaliser(n["_total"], f"Total niveau {n['libelle']}")})
    general = _finaliser(total, "TOTAL GÉNÉRAL")
    classes_classees = [l for n in blocs for l in n["lignes"] if l["presents"]["T"]]
    meilleure = max(classes_classees, key=lambda l: (l["taux"]["T"], l["moyenne"] or 0), default=None)
    moins_bonne = min(classes_classees, key=lambda l: (l["taux"]["T"], l["moyenne"] or 0), default=None)
    resume = {
        "inscrits": general["inscrits"]["T"], "presents": general["presents"]["T"], "moyens": general["moyens"]["T"],
        "taux": general["taux"]["T"], "taux_filles": general["taux"]["F"], "taux_garcons": general["taux"]["G"],
        "filles": {"presents": general["presents"]["F"], "moyens": general["moyens"]["F"]},
        "garcons": {"presents": general["presents"]["G"], "moyens": general["moyens"]["G"]},
        "moyenne": general["moyenne"], "pn": general["pn"], "dn": general["dn"],
        "pn_eleve": general["pn_eleve"], "dn_eleve": general["dn_eleve"],
        "meilleure_classe": {"classe": meilleure["libelle"], "taux": meilleure["taux"]["T"]} if meilleure else None,
        "moins_bonne_classe": {"classe": moins_bonne["libelle"], "taux": moins_bonne["taux"]["T"]} if moins_bonne else None,
    }
    return {"niveaux": blocs, "total": general, "resume": resume}, resultats_mc, sanctions_classes


def _taux_global(etablissement, annee, trimestre):
    """(taux de réussite, moyenne générale) d'un trimestre, ou (None, None)."""
    try:
        data, _, _ = evaluations(etablissement, annee, trimestre)
    except BilanErreur:
        return None, None
    return data["resume"]["taux"], data["resume"]["moyenne"]


# ---------------------------------------------------------------------------
# Commentaire des résultats (2 styles × 2 formulations × 3 niveaux de résultat)
# ---------------------------------------------------------------------------

def _tranche(taux):
    if taux is None or taux < 50:
        return 'faible'
    return 'moyen' if taux < 70 else 'bon'


APPRECIATIONS = {
    'courant': {
        'faible': ["Ce résultat est insuffisant : moins d'un élève sur deux a la moyenne.",
                   "C'est un résultat faible, qui demande un effort de tous."],
        'moyen': ["C'est un résultat moyen, qui peut encore progresser.",
                  "Le résultat est correct, mais il reste des marges de progrès."],
        'bon': ["C'est un bon résultat, qu'il faut maintenir.",
                "Les résultats sont bons dans l'ensemble."],
    },
    'soutenu': {
        'faible': ["Ce résultat demeure en deçà des attentes et appelle des mesures de remédiation.",
                   "Ce taux, nettement insuffisant, commande une mobilisation de l'ensemble de la communauté éducative."],
        'moyen': ["Ce résultat, honorable, demeure perfectible.",
                  "Ce niveau de réussite, certes encourageant, reste en deçà des ambitions de l'établissement."],
        'bon': ["Ce résultat, satisfaisant, mérite d'être consolidé au cours des prochaines évaluations.",
                "Ce niveau de réussite témoigne d'un travail de qualité qu'il convient de pérenniser."],
    },
}


def _phrase_sexes(r, style):
    f, g = r["taux_filles"], r["taux_garcons"]
    fp, gp = r["filles"], r["garcons"]
    if not fp["presents"] or not gp["presents"]:
        return ""
    detail_f = f"{fp['moyens']} filles sur {fp['presents']} ({fr(f)} %)"
    detail_g = f"{gp['moyens']} garçons sur {gp['presents']} ({fr(g)} %)"
    if style == 'courant':
        if f > g:
            return f" Les filles réussissent mieux que les garçons : {detail_f} ont la moyenne, contre {detail_g}."
        if g > f:
            return f" Les garçons réussissent mieux que les filles : {detail_g} ont la moyenne, contre {detail_f}."
        return f" Filles et garçons réussissent de la même façon : {detail_f}, {detail_g}."
    if f > g:
        return (f" Les filles se distinguent avec un taux de réussite de {fr(f)} % ({fp['moyens']} sur {fp['presents']}),"
                f" contre {fr(g)} % chez les garçons ({gp['moyens']} sur {gp['presents']}).")
    if g > f:
        return (f" Les garçons se distinguent avec un taux de réussite de {fr(g)} % ({gp['moyens']} sur {gp['presents']}),"
                f" contre {fr(f)} % chez les filles ({fp['moyens']} sur {fp['presents']}).")
    return f" Filles et garçons affichent un taux de réussite identique de {fr(f)} %."


def _phrase_extremes(r, style):
    haut, bas = r["pn_eleve"], r["dn_eleve"]
    if not haut:
        return ""
    if style == 'courant':
        return (f" La meilleure moyenne est de {fr(r['pn'])}/20 ; elle revient à l'élève {haut['nom']} ({haut['classe']})."
                f" La plus faible est de {fr(r['dn'])}/20, en {bas['classe']} (élève {bas['nom']}).")
    return (f" La meilleure moyenne, {fr(r['pn'])}/20, est l'œuvre de l'élève {haut['nom']} ({haut['classe']}),"
            f" tandis que la plus faible, {fr(r['dn'])}/20, revient à l'élève {bas['nom']} ({bas['classe']}).")


def _phrase_classes(r, style):
    m, b = r["meilleure_classe"], r["moins_bonne_classe"]
    if not m or not b or m["classe"] == b["classe"]:
        return ""
    if style == 'courant':
        return (f" La classe qui réussit le mieux est {m['classe']} ({fr(m['taux'], 1)} %),"
                f" celle qui réussit le moins est {b['classe']} ({fr(b['taux'], 1)} %).")
    return (f" Si la classe de {m['classe']} se démarque avec {fr(m['taux'], 1)} % de réussite,"
            f" celle de {b['classe']} ({fr(b['taux'], 1)} %) appelle une attention particulière.")


def _phrase_evolution(r, style):
    prec = r.get("precedent")
    if not prec or prec.get("taux") is None or r["taux"] is None:
        return ""
    ecart = round(r["taux"] - prec["taux"], 2)
    if abs(ecart) < 0.01:
        return (f" Le taux est stable par rapport au {prec['libelle']}." if style == 'courant'
                else f" Ce taux demeure stable par rapport au {prec['libelle']}.")
    sens = 'hausse' if ecart > 0 else 'baisse'
    if style == 'courant':
        return f" Par rapport au {prec['libelle']} ({fr(prec['taux'])} %), le taux est en {sens} de {fr(abs(ecart))} points."
    return (f" Comparé au {prec['libelle']} ({fr(prec['taux'])} %), ce taux enregistre une {sens}"
            f" de {fr(abs(ecart))} points.")


def generer_commentaire(r, style='courant', formule=0, trimestre_libelle='trimestre'):
    """Commentaire des résultats à partir du résumé des évaluations."""
    if not r["presents"]:
        return "Aucune moyenne n'est encore calculée pour ce trimestre."
    style = style if style in APPRECIATIONS else 'courant'
    formule = 1 if formule == 1 else 0
    appreciation = APPRECIATIONS[style][_tranche(r["taux"])][formule]
    absents = r["inscrits"] - r["presents"]
    if style == 'courant':
        if formule == 0:
            texte = (f"Sur {r['inscrits']} élèves inscrits, {r['presents']} ont composé et {r['moyens']} ont obtenu la moyenne,"
                     f" soit un taux de réussite de {fr(r['taux'])} %. {appreciation}"
                     + _phrase_sexes(r, style) + _phrase_extremes(r, style) + _phrase_classes(r, style)
                     + f" La moyenne générale de l'établissement est de {fr(r['moyenne'])}/20."
                     + _phrase_evolution(r, style))
        else:
            texte = (f"Ce trimestre, {fr(r['taux'])} % des élèves ont la moyenne : {r['moyens']} élèves sur les"
                     f" {r['presents']} qui ont composé ({r['inscrits']} inscrits"
                     + (f", {absents} absent{'s' if absents > 1 else ''}" if absents else "") + f"). {appreciation}"
                     + _phrase_sexes(r, style)
                     + f" La moyenne générale est de {fr(r['moyenne'])}/20." + _phrase_extremes(r, style)
                     + _phrase_classes(r, style) + _phrase_evolution(r, style))
    else:
        if formule == 0:
            texte = (f"Il ressort de l'examen des résultats du {trimestre_libelle} que, sur {r['inscrits']} élèves"
                     f" régulièrement inscrits, {r['presents']} ont pris part aux évaluations. Parmi eux, {r['moyens']}"
                     f" ont obtenu une moyenne supérieure ou égale à 10/20, soit un taux de réussite de {fr(r['taux'])} %."
                     f" {appreciation}" + _phrase_sexes(r, style) + _phrase_extremes(r, style)
                     + f" La moyenne générale de l'établissement s'établit à {fr(r['moyenne'])}/20."
                     + _phrase_evolution(r, style))
        else:
            texte = (f"Au terme du {trimestre_libelle}, le taux de réussite de l'établissement s'établit à {fr(r['taux'])} %,"
                     f" soit {r['moyens']} élèves ayant atteint ou dépassé la moyenne sur les {r['presents']} présents aux"
                     f" évaluations, pour un effectif de {r['inscrits']} inscrits. {appreciation}"
                     + _phrase_sexes(r, style) + _phrase_classes(r, style) + _phrase_extremes(r, style)
                     + f" La moyenne générale ressort à {fr(r['moyenne'])}/20." + _phrase_evolution(r, style))
    return ' '.join(texte.split())


# ---------------------------------------------------------------------------
# I.2 Synthèse pédagogique
# ---------------------------------------------------------------------------

def _etat(ratio, attendu, seuil_ok=0.9, seuil_retard=0.7):
    """'ok' | 'retard' | 'retard_important' | None selon l'écart à l'attendu."""
    if ratio is None or not attendu:
        return None
    r = ratio / attendu
    return 'ok' if r >= seuil_ok else 'retard' if r >= seuil_retard else 'retard_important'


def _etat_presence(presence):
    if presence is None:
        return None
    return 'ok' if presence >= 0.97 else 'retard' if presence >= 0.9 else 'retard_important'


def _cle_bloc(avec_filieres, matiere, classe):
    if not avec_filieres:
        return 'tout'
    if (matiere.type_enseignement or 'general') == 'professionnel':
        return f"f{classe.filiere_id}" if classe.filiere_id else 'sans'
    return 'esg'


def _ligne_synthese(libelle, cle):
    return {"cle": cle, "libelle": libelle, "mc_ids": [], "dues_calculees": 0.0, "programmees": 0.0, "absences": 0.0,
            "hebdo": 0.0,
            "prevus": dict.fromkeys(CHAMPS_PROGRESSION, 0), "faits": dict.fromkeys(CHAMPS_PROGRESSION, 0),
            "composes": 0, "reussis": 0, "_enseignants": set(), "sans_emploi_du_temps": 0}


def _completer(l, attendu, corrections=None, reussite=True):
    corr = (corrections or {}).get(l["cle"]) if corrections is not None else None
    dues = float(corr["valeur"]) if corr else l["dues_calculees"]
    faites = max(0.0, l["programmees"] - l["absences"])
    out = {k: v for k, v in l.items() if not k.startswith('_')}
    out.update({
        "dues": round(dues, 1), "dues_calculees": round(l["dues_calculees"], 1), "programmees": round(l["programmees"], 1),
        "hebdo": round(l["hebdo"], 1),
        "absences": round(l["absences"], 1), "faites": round(faites, 1),
        "correction": corr,
        "enseignants": len(l["_enseignants"]) if "_enseignants" in l else l.get("enseignants", 0),
        "taux_heures": _pct(faites, dues, 1),
        "taux_lecons": _pct(l["faits"]["lecons"], l["prevus"]["lecons"], 1),
        "taux_lecons_digitalisees": _pct(l["faits"]["lecons_digitalisees"], l["prevus"]["lecons_digitalisees"], 1),
        "taux_tp": _pct(l["faits"]["tp"], l["prevus"]["tp"], 1),
        "taux_tp_digitalises": _pct(l["faits"]["tp_digitalises"], l["prevus"]["tp_digitalises"], 1),
        "taux_reussite": _pct(l["reussis"], l["composes"], 2) if reussite else None,
        "presence": _pct(faites, l["programmees"], 1),
    })
    if not reussite:
        out["composes"] = out["reussis"] = None
    out["etats"] = {
        "heures": _etat(_ratio(faites, dues), attendu),
        "lecons": _etat(_ratio(l["faits"]["lecons"], l["prevus"]["lecons"]), attendu),
        "tp": _etat(_ratio(l["faits"]["tp"], l["prevus"]["tp"]), attendu),
        "reussite": None if out["taux_reussite"] is None else (
            'ok' if out["taux_reussite"] >= 50 else 'retard' if out["taux_reussite"] >= 35 else 'retard_important'),
        "presence": _etat_presence(_ratio(faites, l["programmees"])),
    }
    return out


def _somme(lignes, libelle, cle):
    s = _ligne_synthese(libelle, cle)
    s["_enseignants"] = set()
    s["dues_calculees_corrigees"] = 0.0
    for l in lignes:
        s["dues_calculees"] += l["dues"]  # dues effectives (corrections comprises)
        s["programmees"] += l["programmees"]
        s["absences"] += l["absences"]
        s["hebdo"] += l["hebdo"]
        for k in CHAMPS_PROGRESSION:
            s["prevus"][k] += l["prevus"][k]
            s["faits"][k] += l["faits"][k]
        s["composes"] += l["composes"] or 0
        s["reussis"] += l["reussis"] or 0
        s["_enseignants"] |= set(l["_enseignant_ids"])
        s["mc_ids"] += l["mc_ids"]
        s["sans_emploi_du_temps"] += l["sans_emploi_du_temps"]
    s.pop("dues_calculees_corrigees")
    return s


def synthese(etablissement, annee, trimestres, trimestre, resultats_mc, eval_total, corrections):
    liens = liens_etablissement(etablissement.id)
    mc_ids = [mc.id for mc in liens]
    dues, programmees, hebdo = heures_par_mc(annee, trimestres, trimestre, mc_ids)
    total_dues, total_prog = sum(dues.values()), sum(programmees.values())
    index = trimestres.index(trimestre)
    attendu = (total_prog / total_dues) if total_dues else (index + 1) / len(trimestres)

    # Absences cumulées jusqu'à la fin du trimestre.
    absences = defaultdict(float)
    for a in AbsenceEnseignant.query.filter(AbsenceEnseignant.etablissement_id == etablissement.id,
                                            AbsenceEnseignant.annee_scolaire_id == annee.id,
                                            AbsenceEnseignant.date <= borne_fin(trimestre)).all():
        absences[a.matiere_classe_id] += float(a.heures)

    prevus = {p.matiere_classe_id: p for p in ProgressionPrevue.query.filter(
        ProgressionPrevue.annee_scolaire_id == annee.id, ProgressionPrevue.matiere_classe_id.in_(mc_ids or [0])).all()}
    seq_ids = [s.id for t in trimestres[:index + 1] for s in t.sequences]
    faits = defaultdict(lambda: dict.fromkeys(CHAMPS_PROGRESSION, 0))
    for p in ProgressionSequence.query.filter(ProgressionSequence.sequence_id.in_(seq_ids or [0]),
                                              ProgressionSequence.matiere_classe_id.in_(mc_ids or [0])).all():
        for k in CHAMPS_PROGRESSION:
            faits[p.matiere_classe_id][k] += getattr(p, k) or 0

    filieres = Filiere.query.filter_by(etablissement_id=etablissement.id).order_by(Filiere.ordre, Filiere.code).all()
    avec_filieres = bool(filieres)
    classes = {c.id: c for c in Classe.query.filter(Classe.id.in_({mc.classe_id for mc in liens} or {0})).all()}
    matieres = {m.id: m for m in Matiere.query.filter(Matiere.id.in_({mc.matiere_id for mc in liens} or {0})).all()}

    lignes = {}
    for mc in liens:
        classe, matiere = classes.get(mc.classe_id), matieres.get(mc.matiere_id)
        if not classe or not matiere:
            continue
        bloc = _cle_bloc(avec_filieres, matiere, classe)
        cle = f"{bloc}:{matiere.id}"
        l = lignes.setdefault(cle, _ligne_synthese(matiere.libelle, cle) | {"bloc": bloc, "_enseignant_ids": set()})
        l["mc_ids"].append(mc.id)
        l["dues_calculees"] += dues.get(mc.id, 0)
        l["programmees"] += programmees.get(mc.id, 0)
        l["absences"] += absences.get(mc.id, 0)
        l["hebdo"] += hebdo.get(mc.id, 0)
        if not hebdo.get(mc.id):
            l["sans_emploi_du_temps"] += 1
        p = prevus.get(mc.id)
        for k in CHAMPS_PROGRESSION:
            l["prevus"][k] += getattr(p, k) if p else 0
            l["faits"][k] += faits[mc.id][k]
        r = resultats_mc.get(mc.id, [0, 0])
        l["composes"] += r[0]
        l["reussis"] += r[1]
        l["_enseignant_ids"].add(mc.enseignant_id)
        l["_enseignants"].add(mc.enseignant_id)

    # Blocs, dans l'ordre : général, filières, sans filière.
    definitions = []
    if not avec_filieres:
        definitions.append(('tout', 'Toutes les disciplines', None, None))
    else:
        definitions.append(('esg', 'Enseignement général', 'ESG', None))
        definitions += [(f"f{f.id}", f.libelle or f.code, f.code, f.regroupement) for f in filieres]
        definitions.append(('sans', 'Classes sans filière', 'Sans filière', None))

    blocs, regroupements = [], {}
    for cle_bloc, libelle, code, regroupement in definitions:
        brutes = sorted((l for l in lignes.values() if l["bloc"] == cle_bloc), key=lambda l: l["libelle"].lower())
        if not brutes:
            continue
        completes = []
        for l in brutes:
            c = _completer(l, attendu, corrections)
            c["_enseignant_ids"] = l["_enseignant_ids"]
            completes.append(c)
        total = _completer(_somme(completes, f"TOTAL {code or libelle}", f"total:{cle_bloc}"), attendu, reussite=False)
        blocs.append({"cle": cle_bloc, "code": code, "libelle": libelle, "regroupement": regroupement,
                      "lignes": completes, "total": total})
        if regroupement:
            regroupements.setdefault(regroupement, []).extend(completes)

    totaux_regroupements = []
    for nom, membres in regroupements.items():
        codes = [b["code"] for b in blocs if b["regroupement"] == nom]
        totaux_regroupements.append(_completer(_somme(membres, f"TOTAL {nom} ({' + '.join(codes)})", f"regroupement:{nom}"),
                                               attendu, reussite=False))
    toutes = [l for b in blocs for l in b["lignes"]]
    total = _completer(_somme(toutes, "TOTAL DE L'ÉTABLISSEMENT", "total:etablissement"), attendu, reussite=False)
    # Réussite de l'établissement : élèves (et non notes par matière), comme le bilan papier.
    total["composes"] = eval_total["presents"]["T"]
    total["reussis"] = eval_total["moyens"]["T"]
    total["taux_reussite"] = eval_total["taux"]["T"]
    for b in blocs:
        for l in b["lignes"]:
            l.pop("_enseignant_ids", None)

    feries, complet = calendrier(annee, trimestres)
    return {
        "attendu": round(attendu * 100, 1),
        "calendrier_complet": complet,
        "semaines_par_trimestre_defaut": SEMAINES_PAR_TRIMESTRE_DEFAUT,
        "avec_filieres": avec_filieres,
        "blocs": blocs, "regroupements": totaux_regroupements, "total": total,
        "sans_emploi_du_temps": sum(1 for mc in liens if not hebdo.get(mc.id)),
        "nb_matieres_classe": len(liens),
    }


# ---------------------------------------------------------------------------
# Analyse des données
# ---------------------------------------------------------------------------

LIBELLES_INDICATEURS = {
    'heures': ("Couverture des heures", 'bx-time-five'),
    'programmes': ("Couverture des programmes", 'bx-book-open'),
    'tp': ("Réalisation des TP en présentiel", 'bx-wrench'),
    'lecons_digitalisees': ("Leçons digitalisées", 'bx-laptop'),
    'tp_digitalises': ("TP digitalisés", 'bx-desktop'),
    'assiduite': ("Assiduité des enseignants", 'bx-user-check'),
}

QUALIFICATIFS = {'ok': "dans les temps", 'retard': "en léger retard", 'retard_important': "en retard important"}


def analyse(syn, absences_par_enseignant, textes):
    t = syn["total"]
    attendu = syn["attendu"]
    nb_retard = sum(1 for b in syn["blocs"] for l in b["lignes"] if l["etats"]["lecons"] == 'retard_important')

    def indic(cle, valeur, reference, etat, texte):
        libelle, icone = LIBELLES_INDICATEURS[cle]
        return {"cle": cle, "libelle": libelle, "icone": icone, "valeur": valeur, "reference": reference,
                "etat": etat if valeur is not None else None,
                "texte_genere": texte, "texte": textes.get(cle) or texte, "retouche": bool(textes.get(cle))}

    def sans_donnees(quoi):
        return f"Aucune donnée n'a encore été saisie pour {quoi}."

    out = []
    v = t["taux_heures"]
    out.append(indic('heures', v, attendu, _etat(v and v / 100, attendu / 100),
                     sans_donnees("les heures (emploi du temps vide)") if v is None else
                     f"Le taux de couverture des heures d'enseignement est de {fr(v)} %. À cette date, on attend environ"
                     f" {fr(attendu, 0)} % : le volume horaire est {QUALIFICATIFS[_etat(v / 100, attendu / 100)]}."
                     + (f" Les {fr(t['absences'], 0)} heures d'absence des enseignants expliquent l'essentiel de l'écart."
                        if t["absences"] else "")))
    v = t["taux_lecons"]
    e = _etat(v and v / 100, attendu / 100)
    out.append(indic('programmes', v, attendu, e,
                     sans_donnees("les leçons prévues") if v is None else
                     f"Le taux de couverture des programmes est de {fr(v)} % pour environ {fr(attendu, 0)} % attendus :"
                     f" les programmes sont {QUALIFICATIFS[e]}."
                     + (f" {nb_retard} discipline{'s sont' if nb_retard > 1 else ' est'} en retard important."
                        if nb_retard else "")))
    v = t["taux_tp"]
    e = _etat(v and v / 100, attendu / 100)
    out.append(indic('tp', v, attendu, e,
                     sans_donnees("les TP prévus") if v is None else
                     f"Le taux de réalisation des TP en présentiel est de {fr(v)} % ({t['faits']['tp']} TP faits sur"
                     f" {t['prevus']['tp']} prévus) : il est {QUALIFICATIFS[e]}."))
    v = t["taux_lecons_digitalisees"]
    e = _etat(v and v / 100, attendu / 100)
    out.append(indic('lecons_digitalisees', v, attendu, e,
                     sans_donnees("les leçons digitalisées") if v is None else
                     f"{t['faits']['lecons_digitalisees']} leçons digitalisées ont été faites sur"
                     f" {t['prevus']['lecons_digitalisees']} prévues, soit {fr(v)} %."
                     + (" Ce point est à améliorer." if e != 'ok' else " C'est conforme au calendrier.")))
    v = t["taux_tp_digitalises"]
    e = _etat(v and v / 100, attendu / 100)
    out.append(indic('tp_digitalises', v, attendu, e,
                     sans_donnees("les TP digitalisés") if v is None else
                     f"Le taux de réalisation des TP digitalisés est de {fr(v)} % ({t['faits']['tp_digitalises']} sur"
                     f" {t['prevus']['tp_digitalises']})." + (" Il est à améliorer." if e != 'ok' else "")))
    v = t["presence"]
    e = _etat_presence(v and v / 100)
    principaux = [a for a in absences_par_enseignant if a["heures"]][:2]
    out.append(indic('assiduite', v, 100, e,
                     sans_donnees("l'emploi du temps") if v is None else
                     f"Le taux de présence des enseignants est de {fr(v)} % ({fr(t['absences'], 0)} heures d'absence sur"
                     f" {fr(t['programmees'], 0)} heures programmées)."
                     + (" " + " ; ".join(f"{a['nom']} : {fr(a['heures'], 0)} h" for a in principaux) + "."
                        if principaux else " Aucune absence n'a été signalée.")))

    lignes = [l for b in syn["blocs"] for l in b["lignes"]]
    vigilance = []
    retards = sorted((l for l in lignes if l["taux_lecons"] is not None and l["etats"]["lecons"] == 'retard_important'),
                     key=lambda l: l["taux_lecons"])[:3]
    if retards:
        vigilance.append("Programmes les plus en retard : "
                         + ", ".join(f"{l['libelle']} ({fr(l['taux_lecons'], 0)} %)" for l in retards) + ".")
    faibles = sorted((l for l in lignes if l["composes"] and l["composes"] >= 10 and l["taux_reussite"] is not None
                      and l["taux_reussite"] < 50), key=lambda l: l["taux_reussite"])[:3]
    if faibles:
        heures_ok = all(l["etats"]["heures"] == 'ok' for l in faibles)
        vigilance.append("Taux de réussite les plus faibles : "
                         + ", ".join(f"{l['libelle']} ({fr(l['taux_reussite'], 1)} %)" for l in faibles) + "."
                         + (" Les heures y sont pourtant faites : la difficulté porte sur les apprentissages."
                            if heures_ok else ""))
    for l in lignes:
        if l["programmees"] and l["absences"] / l["programmees"] >= 0.15:
            vigilance.append(f"{l['libelle']} : {fr(l['absences'], 0)} h d'absence sur {fr(l['programmees'], 0)} programmées"
                             + (f", et seulement {fr(l['taux_reussite'], 1)} % de réussite."
                                if l["taux_reussite"] is not None and l["taux_reussite"] < 50 else "."))
    return {"indicateurs": out, "vigilance": vigilance[:5]}


# ---------------------------------------------------------------------------
# Étapes, absences par enseignant, progressions manquantes
# ---------------------------------------------------------------------------

def _nom_enseignant(e):
    return f"{(e.nom or '').upper()} {(e.prenom or '').title()}".strip() if e else '—'


def absences_par_enseignant(etablissement_id, annee, trimestres, trimestre):
    """Heures d'absence cumulées par enseignant jusqu'à la fin du trimestre (ordre décroissant)."""
    totaux = defaultdict(float)
    for ens_id, heures in (db.session.query(AbsenceEnseignant.enseignant_id, AbsenceEnseignant.heures)
                           .filter(AbsenceEnseignant.etablissement_id == etablissement_id,
                                   AbsenceEnseignant.annee_scolaire_id == annee.id,
                                   AbsenceEnseignant.date <= borne_fin(trimestre)).all()):
        totaux[ens_id] += float(heures)
    enseignants = {e.id: e for e in Enseignant.query.filter(Enseignant.id.in_(totaux.keys() or [0])).all()}
    return sorted(({"enseignant_id": i, "nom": _nom_enseignant(enseignants.get(i)), "heures": h}
                   for i, h in totaux.items()), key=lambda a: -a["heures"])


def progressions_manquantes(etablissement_id, annee, trimestre):
    """Enseignants dont la progression n'est pas complète pour le trimestre :
    prévus de l'année et réalisé de chaque séquence du trimestre."""
    liens = liens_etablissement(etablissement_id)
    seq_ids = [s.id for s in trimestre.sequences]
    mc_ids = [mc.id for mc in liens]
    prevus = {p.matiere_classe_id for p in ProgressionPrevue.query.filter(
        ProgressionPrevue.annee_scolaire_id == annee.id, ProgressionPrevue.matiere_classe_id.in_(mc_ids or [0])).all()}
    saisies = {(p.matiere_classe_id, p.sequence_id) for p in ProgressionSequence.query.filter(
        ProgressionSequence.sequence_id.in_(seq_ids or [0]), ProgressionSequence.matiere_classe_id.in_(mc_ids or [0])).all()}
    par_enseignant = defaultdict(list)
    for mc in liens:
        par_enseignant[mc.enseignant_id].append(mc)
    enseignants = {e.id: e for e in Enseignant.query.filter(Enseignant.id.in_(par_enseignant.keys() or [0])).all()}
    manquants = []
    for ens_id, mcs in par_enseignant.items():
        incomplet = [mc for mc in mcs if mc.id not in prevus or any((mc.id, s) not in saisies for s in seq_ids)]
        if incomplet:
            e = enseignants.get(ens_id)
            manquants.append({"enseignant_id": ens_id, "nom": _nom_enseignant(e),
                              "utilisateur_id": e.utilisateur_id if e else None, "manquantes": len(incomplet)})
    manquants.sort(key=lambda m: m["nom"])
    return len(par_enseignant), manquants


def etapes(etablissement, annee, trimestre, sanctions_classes, bt):
    sequences = trier_sequences(trimestre.sequences)
    ouvertes = [s.libelle for s in sequences if not s.est_verrouillee()]
    total_ens, manquants = progressions_manquantes(etablissement.id, annee, trimestre)
    debut = trimestre.date_debut or date.min
    q = AbsenceEnseignant.query.filter(AbsenceEnseignant.etablissement_id == etablissement.id,
                                       AbsenceEnseignant.annee_scolaire_id == annee.id,
                                       AbsenceEnseignant.date >= debut, AbsenceEnseignant.date <= borne_fin(trimestre))
    derniere = q.order_by(AbsenceEnseignant.cree_le.desc()).first()
    sans_conseil = [c["classe"] for c in sanctions_classes if not c["valide"]]
    raisons = bt.lire('avis_raisons', []) if bt else []
    return [
        {"cle": "notes", "libelle": "Notes",
         "etat": 'ok' if sequences and not ouvertes else 'warn',
         "detail": ("Aucune séquence dans ce trimestre" if not sequences else
                    f"Séquences {', '.join(s.libelle for s in sequences)} clôturées" if not ouvertes else
                    f"Saisie encore ouverte : {', '.join(ouvertes)}")},
        {"cle": "progressions", "libelle": "Progressions",
         "etat": 'ok' if not manquants else 'warn',
         "detail": f"{total_ens - len(manquants)} enseignant{'s' if total_ens - len(manquants) > 1 else ''} sur {total_ens} ont saisi",
         "fait": total_ens - len(manquants), "total": total_ens, "manquants": manquants},
        {"cle": "absences", "libelle": "Absences enseignants",
         "etat": 'ok' if derniere else 'info',
         "detail": (f"Dernière saisie le {derniere.date.strftime('%d/%m')}" + (f" par {derniere.signale_par}" if derniere.signale_par else "")
                    if derniere else "Aucune absence signalée ce trimestre")},
        {"cle": "sanctions", "libelle": "Sanctions de conduite",
         "etat": 'ok' if not sans_conseil else 'warn',
         "detail": ("Validées en conseil pour toutes les classes" if not sans_conseil else
                    f"{len(sans_conseil)} classe{'s' if len(sans_conseil) > 1 else ''} sans conseil : {', '.join(sans_conseil[:4])}"
                    + ('…' if len(sans_conseil) > 4 else '')),
         "classes": sans_conseil},
        {"cle": "avis", "libelle": "Avis du chef d'étab.",
         "etat": 'ok' if raisons or (bt and bt.avis_intro) else 'todo',
         "detail": f"{len(raisons)} raison{'s' if len(raisons) > 1 else ''} saisie{'s' if len(raisons) > 1 else ''}" if raisons else "Pas encore rédigé"},
    ]


# ---------------------------------------------------------------------------
# Bilan complet
# ---------------------------------------------------------------------------

def _qualificatif_reussite(taux):
    if taux is None:
        return "non encore connu"
    return "insuffisant" if taux < 50 else "moyen" if taux < 70 else "satisfaisant"


def intro_avis(taux):
    if taux is None:
        return "Les résultats de ce trimestre s'expliquent par :"
    return f"Le taux de réussite, qui est de {fr(taux)} %, est {_qualificatif_reussite(taux)}. Il s'explique par :"


def suggestions_raisons(etablissement_id, exclure_trimestre_id=None):
    vues, out = set(), []
    for bt in BilanTrimestre.query.filter(BilanTrimestre.etablissement_id == etablissement_id).all():
        if bt.trimestre_id == exclure_trimestre_id:
            continue
        for r in bt.lire('avis_raisons', []):
            if r and r.lower() not in vues:
                vues.add(r.lower())
                out.append(r)
    for r in RAISONS_SUGGEREES:
        if r.lower() not in vues:
            vues.add(r.lower())
            out.append(r)
    return out


def construire_bilan(etablissement, annee_id, trimestre_id, avec_precedent=True):
    annee, trimestres, trimestre = annee_et_trimestre(etablissement, annee_id, trimestre_id)
    if not trimestre.sequences:
        raise BilanErreur("Ce trimestre n'a encore aucune séquence : rien à analyser.")
    bt = bilan_trimestre(etablissement.id, trimestre.id)
    corrections = bt.lire('heures_corrigees', {}) if bt else {}

    evals, resultats_mc, sanctions_classes = evaluations(etablissement, annee, trimestre)
    index = trimestres.index(trimestre)
    if avec_precedent and index > 0 and trimestres[index - 1].sequences:
        taux, moyenne = _taux_global(etablissement, annee, trimestres[index - 1])
        evals["resume"]["precedent"] = {"libelle": trimestres[index - 1].libelle, "taux": taux, "moyenne": moyenne}

    syn = synthese(etablissement, annee, trimestres, trimestre, resultats_mc, evals["total"], corrections)
    absences = absences_par_enseignant(etablissement.id, annee, trimestres, trimestre)
    ana = analyse(syn, absences, bt.lire('analyse_textes', {}) if bt else {})

    style = bt.commentaire_style if bt else 'courant'
    formule = bt.commentaire_formule if bt else 0
    libelle_trimestre = trimestre.libelle
    variantes = {s: [generer_commentaire(evals["resume"], s, f, libelle_trimestre) for f in (0, 1)]
                 for s in ('courant', 'soutenu')}
    commentaire = {"style": style, "formule": formule, "variantes": variantes,
                   "texte": (bt.commentaire_texte if bt and bt.commentaire_texte else variantes[style][formule]),
                   "retouche": bool(bt and bt.commentaire_texte)}

    alertes = []
    if not syn["calendrier_complet"]:
        alertes.append(f"Les dates de début et de fin des trimestres ne sont pas toutes renseignées : les heures dues "
                       f"sont estimées sur {SEMAINES_PAR_TRIMESTRE_DEFAUT} semaines par trimestre.")
    if syn["sans_emploi_du_temps"]:
        alertes.append(f"{syn['sans_emploi_du_temps']} matière(s)-classe(s) sur {syn['nb_matieres_classe']} n'ont aucun "
                       f"cours dans l'emploi du temps : leurs heures dues valent 0 (corrigez-les si besoin).")

    avis = {
        "intro": (bt.avis_intro if bt and bt.avis_intro else intro_avis(evals["resume"]["taux"])),
        "intro_generee": intro_avis(evals["resume"]["taux"]),
        "raisons": bt.lire('avis_raisons', []) if bt else [],
        "mesures": bt.lire('avis_mesures', []) if bt else [],
        "suggestions": suggestions_raisons(etablissement.id, trimestre.id),
    }

    etab = etablissement.to_dict()
    return {
        "etablissement": etab,
        "annee": {"id": annee.id, "libelle": annee.libelle},
        "trimestre": {"id": trimestre.id, "libelle": trimestre.libelle, "rang": index + 1,
                      "date_debut": trimestre.date_debut.isoformat() if trimestre.date_debut else None,
                      "date_fin": trimestre.date_fin.isoformat() if trimestre.date_fin else None},
        "etapes": etapes(etablissement, annee, trimestre, sanctions_classes, bt),
        "alertes": alertes,
        "evaluations": evals,
        "commentaire": commentaire,
        "synthese": syn,
        "analyse": ana,
        "absences_enseignants": absences,
        "avis": avis,
        "genere_le": datetime.now().strftime('%d/%m/%Y %H:%M'),
    }


# ---------------------------------------------------------------------------
# Écritures (commentaire, analyse, heures dues, avis)
# ---------------------------------------------------------------------------

def _texte(valeur, maxi=5000):
    if valeur is None:
        return None
    if not isinstance(valeur, str):
        raise BilanErreur("Texte invalide")
    valeur = valeur.strip()
    if len(valeur) > maxi:
        raise BilanErreur(f"Texte trop long ({maxi} caractères au plus)")
    return valeur or None


def enregistrer_commentaire(etablissement_id, trimestre, data):
    bt = bilan_trimestre(etablissement_id, trimestre.id, creer=True)
    if 'style' in data:
        if data['style'] not in ('courant', 'soutenu'):
            raise BilanErreur("Style invalide (courant ou soutenu)")
        bt.commentaire_style = data['style']
    if 'formule' in data:
        if data['formule'] not in (0, 1):
            raise BilanErreur("Formulation invalide (0 ou 1)")
        bt.commentaire_formule = data['formule']
    if 'texte' in data:
        bt.commentaire_texte = _texte(data['texte'])
    db.session.commit()


def enregistrer_analyse(etablissement_id, trimestre, data):
    cle = data.get('cle')
    if cle not in LIBELLES_INDICATEURS:
        raise BilanErreur("Indicateur inconnu")
    bt = bilan_trimestre(etablissement_id, trimestre.id, creer=True)
    textes = bt.lire('analyse_textes', {})
    texte = _texte(data.get('texte'))
    if texte:
        textes[cle] = texte
    else:
        textes.pop(cle, None)
    bt.ecrire('analyse_textes', textes)
    db.session.commit()


def enregistrer_heures_dues(etablissement_id, trimestre, data, auteur):
    cle = data.get('cle')
    if not isinstance(cle, str) or ':' not in cle or len(cle) > 80:
        raise BilanErreur("Ligne invalide")
    bt = bilan_trimestre(etablissement_id, trimestre.id, creer=True)
    corrections = bt.lire('heures_corrigees', {})
    valeur = data.get('valeur')
    if valeur in (None, ''):
        corrections.pop(cle, None)
    else:
        try:
            valeur = round(float(valeur), 1)
        except (TypeError, ValueError):
            raise BilanErreur("Nombre d'heures invalide")
        if valeur < 0 or valeur > 100000:
            raise BilanErreur("Nombre d'heures invalide")
        corrections[cle] = {"valeur": valeur, "motif": _texte(data.get('motif'), 255), "par": auteur,
                            "le": datetime.now().strftime('%d/%m/%Y à %H:%M')}
    bt.ecrire('heures_corrigees', corrections)
    db.session.commit()


def _liste_textes(valeurs, nom):
    if valeurs is None:
        return []
    if not isinstance(valeurs, list) or len(valeurs) > 20:
        raise BilanErreur(f"{nom} : liste invalide (20 au plus)")
    return [t for t in (_texte(v, 500) for v in valeurs) if t]


def enregistrer_avis(etablissement_id, trimestre, data):
    bt = bilan_trimestre(etablissement_id, trimestre.id, creer=True)
    if 'intro' in data:
        bt.avis_intro = _texte(data['intro'], 1000)
    if 'raisons' in data:
        bt.ecrire('avis_raisons', _liste_textes(data['raisons'], "Raisons"))
    if 'mesures' in data:
        bt.ecrire('avis_mesures', _liste_textes(data['mesures'], "Mesures"))
    db.session.commit()


# ---------------------------------------------------------------------------
# Sanctions du conseil de classe
# ---------------------------------------------------------------------------

def sanctions_classe(etablissement, classe_id, trimestre_id, classe_ids_restriction=None):
    trimestre = trimestre_scope(etablissement.id, trimestre_id)
    if not trimestre:
        raise BilanErreur("Trimestre introuvable", 404)
    try:
        data = construire_bulletins(etablissement, classe_id, trimestre.annee_scolaire_id, f"tri:{trimestre.id}",
                                    classe_ids_restriction)
    except BulletinErreur as err:
        raise BilanErreur(err.message, err.status)
    bulletins = sorted(data["bulletins"], key=lambda b: b["eleve"]["numero"])
    validees = {s.inscription_id: s for s in SanctionConseil.query.filter(
        SanctionConseil.trimestre_id == trimestre.id,
        SanctionConseil.inscription_id.in_([b["inscription_id"] for b in bulletins] or [0])).all()}
    eleves = []
    for b in bulletins:
        propose = 'blame' if b["travail"]["blame"] else 'avertissement' if b["travail"]["avertissement"] else None
        s = validees.get(b["inscription_id"])
        eleves.append({
            "inscription_id": b["inscription_id"], "numero": b["eleve"]["numero"], "nom": _nom(b["eleve"]),
            "sexe": b["eleve"]["sexe"], "moyenne": b["moyenne"],
            "absences_non_justifiees": b["discipline_totaux"].get("absences_non_justifiees") or 0,
            "exclusions": b["discipline_totaux"].get("exclusions") or 0,
            "travail_propose": propose,
            "travail": s.travail if s else propose,
            "conduite": s.conduite if s else None,
            "valide": s is not None,
        })
    return {"classe": data["classe"], "trimestre": {"id": trimestre.id, "libelle": trimestre.libelle},
            "valide": bool(bulletins) and all(e["valide"] for e in eleves), "eleves": eleves}


def enregistrer_sanctions(etablissement, data, classe_ids_restriction=None):
    trimestre = trimestre_scope(etablissement.id, data.get('trimestre_id'))
    if not trimestre:
        raise BilanErreur("Trimestre introuvable", 404)
    classe = Classe.query.filter_by(id=data.get('classe_id'), etablissement_id=etablissement.id).first()
    if not classe:
        raise BilanErreur("Classe introuvable", 404)
    if classe_ids_restriction is not None and classe.id not in classe_ids_restriction:
        raise BilanErreur("Cette classe ne vous est pas assignée", 403)
    inscriptions = {i.id for i in Inscription.query.filter_by(classe_id=classe.id,
                                                              annee_scolaire_id=trimestre.annee_scolaire_id).all()}
    eleves = data.get('eleves')
    if not isinstance(eleves, list):
        raise BilanErreur("Liste des élèves requise")
    existantes = {s.inscription_id: s for s in SanctionConseil.query.filter(
        SanctionConseil.trimestre_id == trimestre.id, SanctionConseil.inscription_id.in_(inscriptions or {0})).all()}
    for e in eleves:
        iid = e.get('inscription_id')
        if iid not in inscriptions:
            raise BilanErreur("Élève hors de cette classe")
        travail, conduite = e.get('travail') or None, e.get('conduite') or None
        if travail not in (None, 'avertissement', 'blame') or conduite not in (None, 'avertissement', 'blame'):
            raise BilanErreur("Sanction invalide (avertissement, blame ou aucune)")
        s = existantes.get(iid)
        if s is None:
            s = SanctionConseil(inscription_id=iid, trimestre_id=trimestre.id)
            db.session.add(s)
        s.travail, s.conduite = travail, conduite
    db.session.commit()
