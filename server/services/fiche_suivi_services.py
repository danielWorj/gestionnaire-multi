"""Fiches de suivi pédagogique (Annexe n°01 du bilan pédagogique).

Une fiche par matière ET par filière (même pour une matière générale), pour
un trimestre ; une ligne par niveau de la filière où la matière est
enseignée (deux classes du même niveau sont additionnées). Elle est remplie
par l'animateur pédagogique de la matière (désigné par le chef
d'établissement, cf. AnimateurMatiere), ou par le censeur, le chef
d'établissement.

Chaque case vaut, dans l'ordre :
  - ce qui a été saisi pour ce trimestre ;
  - à défaut, une valeur PROPOSÉE :
      heures dues  = emploi du temps × semaines de l'année ;
      heures faites = heures écoulées à la fin du trimestre - absences signalées ;
      leçons / TP (prévus et faits) = chiffres du trimestre précédent ;
      effectif = enseignants de la matière dans ces classes ; en poste = effectif.
Les faits sont cumulés depuis la rentrée : la ligne n'est complète qu'une fois
les leçons (et TP) faites mises à jour pour ce trimestre.
La réussite des élèves vient des notes (moyennes de la matière >= 10).
Le bilan reprend les totaux des fiches (bilan_services.synthese).
"""
from collections import defaultdict
from datetime import date

from extensions import db
from models.bilan_models import (
    AbsenceEnseignant, AnimateurMatiere, CHAMPS_EFFECTIFS, CHAMPS_FAITS, CHAMPS_FICHE, CHAMPS_HEURES, CHAMPS_PREVUS,
    FicheSuivi, FicheSuiviLigne,
)
from models.notification_models import Notification
from models.pedagogie_models import Enseignant, Matiere
from models.structure_models import AnneeScolaire, Filiere, Trimestre, annee_active, cle_trimestre
from services.bilan_services import (
    BilanErreur, _classes_avec_eleves, _nom_enseignant, borne_fin, heures_par_mc, liens_etablissement, trimestre_scope,
)
from services.bulletin_services import BulletinErreur, classe_nom_court, construire_bulletins, niveau_classe
from services.conseil_services import _cle_niveau_texte, _libelle_niveau

# (indicateur, prévu, fait)
PAIRES = (('lecons', 'lecons_prevues', 'lecons_faites'),
          ('lecons_digitalisees', 'lecons_dig_prevues', 'lecons_dig_faites'),
          ('tp', 'tp_prevus', 'tp_faits'),
          ('tp_digitalises', 'tp_dig_prevus', 'tp_dig_faits'))
CHAMPS_TP = ('tp_prevus', 'tp_faits', 'tp_dig_prevus', 'tp_dig_faits')
# Une partie ne peut dépasser son tout.
INCLUSIONS = (('lecons_dig_prevues', 'lecons_prevues', "Les leçons digitalisées prévues", "les leçons prévues"),
              ('lecons_dig_faites', 'lecons_faites', "Les leçons digitalisées faites", "les leçons faites"),
              ('tp_dig_prevus', 'tp_prevus', "Les TP digitalisés prévus", "les TP prévus"),
              ('tp_dig_faits', 'tp_faits', "Les TP digitalisés faits", "les TP faits"),
              ('en_poste', 'effectif', "Les enseignants en poste", "l'effectif"))
MAXI_HEURES = 2000
MAXI_NOMBRE = 1000


# ---------------------------------------------------------------------------
# Contexte
# ---------------------------------------------------------------------------

def contexte(etablissement_id, trimestre_id):
    """-> (année, trimestres de l'année dans l'ordre, trimestre)."""
    trimestre = trimestre_scope(etablissement_id, trimestre_id)
    if not trimestre:
        raise BilanErreur("Trimestre introuvable", 404)
    annee = db.session.get(AnneeScolaire, trimestre.annee_scolaire_id)
    trimestres = sorted(Trimestre.query.filter_by(annee_scolaire_id=annee.id).all(), key=cle_trimestre)
    return annee, trimestres, trimestre


def trimestres(etablissement_id, annee_id=None):
    """Années de l'établissement, trimestres de l'année choisie (par défaut
    l'année active) et trimestre en cours."""
    annees = AnneeScolaire.query.filter_by(etablissement_id=etablissement_id).order_by(AnneeScolaire.id.desc()).all()
    if annee_id:
        annee = next((a for a in annees if a.id == annee_id), None)
        if not annee:
            raise BilanErreur("Année scolaire introuvable", 404)
    else:
        annee = annee_active(etablissement_id) or (annees[0] if annees else None)
    liste = sorted(Trimestre.query.filter_by(annee_scolaire_id=annee.id).all(), key=cle_trimestre) if annee else []
    aujourd_hui = date.today()
    courant = next((t.id for t in liste if t.date_debut and t.date_fin and t.date_debut <= aujourd_hui <= t.date_fin),
                   None)
    if courant is None and liste:
        commences = [t for t in liste if t.date_debut and t.date_debut <= aujourd_hui]
        courant = (commences[-1] if commences else liste[0]).id
    return {"annees": [{"id": a.id, "libelle": a.libelle} for a in annees],
            "annee_id": annee.id if annee else None,
            "trimestres": [{"id": t.id, "libelle": t.libelle,
                            "date_debut": t.date_debut.isoformat() if t.date_debut else None,
                            "date_fin": t.date_fin.isoformat() if t.date_fin else None} for t in liste],
            "courant": courant}


def cle_fiche(matiere_id, filiere_id):
    return f"{matiere_id}:{filiere_id or 0}"


def _p(n, total, decimales=1):
    return round(100 * n / total, decimales) if n is not None and total else None


def _libelle_ligne(classe, avec_filieres):
    """« 1ère année », « 2e année »… dans une filière (comme la fiche papier),
    sinon le niveau de la classe (« 6E », « TLE »…)."""
    if avec_filieres and classe.filiere_id:
        for jeton in reversed(niveau_classe(classe)[1:]):
            if isinstance(jeton, str) and jeton.isdigit():
                n = int(jeton)
                return "1ère année" if n == 1 else f"{n}e année"
    return _libelle_niveau(classe)


# ---------------------------------------------------------------------------
# Périmètre : quelles fiches, quelles lignes
# ---------------------------------------------------------------------------

def perimetre(etablissement_id, annee_id, matiere_ids=None):
    """{(matiere_id, filiere_id|None): {"matiere", "filiere", "niveaux": [...]}}
    dans l'ordre des filières puis des matières. Une ligne (niveau) réunit les
    matières-classes de ce niveau dans la filière."""
    classes_actives = _classes_avec_eleves(etablissement_id, annee_id)
    rang = {c.id: i for i, c in enumerate(classes_actives)}
    liens = liens_etablissement(etablissement_id)
    if rang:
        liens = [mc for mc in liens if mc.classe_id in rang]
    if matiere_ids is not None:
        liens = [mc for mc in liens if mc.matiere_id in matiere_ids]
    filieres = Filiere.query.filter_by(etablissement_id=etablissement_id).order_by(Filiere.ordre, Filiere.code).all()
    avec_filieres = bool(filieres)
    rang_filiere = {f.id: i for i, f in enumerate(filieres)}
    matieres = {m.id: m for m in Matiere.query.filter(Matiere.id.in_({mc.matiere_id for mc in liens} or {0})).all()}

    fiches = {}
    for mc in liens:
        classe, matiere = mc.classe, matieres.get(mc.matiere_id)
        if classe is None or matiere is None:
            continue
        filiere_id = classe.filiere_id if avec_filieres else None
        f = fiches.setdefault((matiere.id, filiere_id), {
            "matiere": matiere, "filiere": classe.filiere if filiere_id else None, "niveaux": {}})
        cle = _cle_niveau_texte(classe)
        n = f["niveaux"].setdefault(cle, {"cle": cle, "libelle": _libelle_ligne(classe, avec_filieres),
                                          "_rang": rang.get(classe.id, 0), "classes": {}, "mcs": []})
        n["_rang"] = min(n["_rang"], rang.get(classe.id, 0))
        n["classes"][classe.id] = classe_nom_court(classe)
        n["mcs"].append(mc)
    for f in fiches.values():
        f["niveaux"] = sorted(f["niveaux"].values(), key=lambda n: n["_rang"])
    ordre = sorted(fiches, key=lambda k: (rang_filiere.get(k[1], len(filieres)), fiches[k]["matiere"].libelle.lower()))
    return {k: fiches[k] for k in ordre}, avec_filieres


# ---------------------------------------------------------------------------
# Données de calcul
# ---------------------------------------------------------------------------

def _heures(annee, trimestres, trimestre, mc_ids):
    dues, programmees, _ = heures_par_mc(annee, trimestres, trimestre, mc_ids)
    absences = defaultdict(float)
    if mc_ids:
        for mc_id, h in (db.session.query(AbsenceEnseignant.matiere_classe_id, AbsenceEnseignant.heures)
                         .filter(AbsenceEnseignant.annee_scolaire_id == annee.id,
                                 AbsenceEnseignant.matiere_classe_id.in_(mc_ids),
                                 AbsenceEnseignant.date <= borne_fin(trimestre)).all()):
            absences[mc_id] += float(h)
    return dues, programmees, absences


def resultats_classes(etablissement, annee, trimestre, classe_ids):
    """{mc: [notes, notes >= 10]} pour ces classes (moyennes du trimestre)."""
    resultats = {}
    if not trimestre.sequences:
        return resultats
    for classe_id in classe_ids:
        try:
            data = construire_bulletins(etablissement, classe_id, annee.id, f"tri:{trimestre.id}")
        except BulletinErreur:
            continue
        for b in data["bulletins"]:
            for g in b["groupes"]:
                for l in g["lignes"]:
                    r = resultats.setdefault(l["matiere_classe_id"], [0, 0])
                    if l["moyenne"] is not None:
                        r[0] += 1
                        r[1] += l["moyenne"] >= 10
    return resultats


def _saisies(etablissement_id, trimestres, trimestre, matiere_ids=None):
    """-> ({(matiere, filiere): fiche du trimestre}, {(matiere, filiere): [fiches précédentes, la plus récente d'abord]})."""
    index = trimestres.index(trimestre)
    rang = {t.id: i for i, t in enumerate(trimestres[:index + 1])}
    q = FicheSuivi.query.filter(FicheSuivi.etablissement_id == etablissement_id,
                                FicheSuivi.trimestre_id.in_(rang.keys()))
    if matiere_ids is not None:
        q = q.filter(FicheSuivi.matiere_id.in_(matiere_ids or {0}))
    actuelles, precedentes = {}, defaultdict(list)
    for f in q.all():
        cle = (f.matiere_id, f.filiere_id)
        if rang[f.trimestre_id] == index:
            actuelles[cle] = f
        else:
            precedentes[cle].append((rang[f.trimestre_id], f))
    return actuelles, {k: [f for _, f in sorted(v, key=lambda x: -x[0])] for k, v in precedentes.items()}


def _lignes_par_niveau(fiche):
    return {l.niveau_cle: l for l in fiche.lignes} if fiche else {}


def _taux(v, composes, reussis):
    out = {cle: _p(v[fait], v[prevu]) for cle, prevu, fait in PAIRES}
    out["heures"] = _p(v["heures_faites"], v["heures_dues"])
    out["assiduite"] = _p(v["en_poste"], v["effectif"])
    out["reussite"] = _p(reussis, composes, 2)
    return out


def _ligne(niveau, saisie, precedentes, dues, programmees, absences, resultats, sans_tp):
    mcs = niveau["mcs"]
    ids = sorted({mc.enseignant_id for mc in mcs if mc.enseignant_id})
    saisies = saisie.saisies() if saisie else dict.fromkeys(CHAMPS_FICHE)
    proposes = dict.fromkeys(CHAMPS_FICHE)
    proposes["heures_dues"] = round(sum(dues.get(mc.id, 0) for mc in mcs), 1)
    proposes["heures_faites"] = round(max(0.0, sum(programmees.get(mc.id, 0) - absences.get(mc.id, 0) for mc in mcs)), 1)
    for k in CHAMPS_PREVUS + CHAMPS_FAITS:
        proposes[k] = next((getattr(l, k) for l in precedentes if getattr(l, k) is not None), None)
    proposes["effectif"] = len(ids)
    valeurs = {k: saisies[k] if saisies[k] is not None else proposes[k] for k in CHAMPS_FICHE}
    if saisies["en_poste"] is None:
        proposes["en_poste"] = valeurs["en_poste"] = valeurs["effectif"]
    if sans_tp:
        for k in CHAMPS_TP:
            valeurs[k] = proposes[k] = None
    if resultats is None:
        composes = reussis = None
    else:
        composes = sum(resultats.get(mc.id, [0, 0])[0] for mc in mcs)
        reussis = sum(resultats.get(mc.id, [0, 0])[1] for mc in mcs)
    a_remplir = []
    if valeurs["lecons_prevues"] is None:
        a_remplir.append("lecons_prevues")
    if saisies["lecons_faites"] is None:
        a_remplir.append("lecons_faites")
    if not sans_tp:
        if valeurs["tp_prevus"] is None:
            a_remplir.append("tp_prevus")
        if saisies["tp_faits"] is None:
            a_remplir.append("tp_faits")
    return {
        "cle": niveau["cle"], "libelle": niveau["libelle"], "classes": list(niveau["classes"].values()),
        "classe_ids": list(niveau["classes"].keys()),
        "enseignant_ids": ids, "effectif_ajuste": valeurs["effectif"] != len(ids),
        "valeurs": valeurs, "saisies": saisies, "proposes": proposes,
        "composes": composes, "reussis": reussis, "taux": _taux(valeurs, composes, reussis),
        "a_remplir": a_remplir, "complete": not a_remplir,
    }


def agreger(elements):
    """Somme de lignes (ou de totaux) : {valeurs, taux, composes, reussis,
    enseignant_ids, effectif_ajuste}. L'effectif compte chaque enseignant une
    fois, sauf si un effectif a été corrigé à la main (on additionne alors)."""
    v = {}
    for k in CHAMPS_HEURES + CHAMPS_PREVUS + CHAMPS_FAITS:
        xs = [e["valeurs"][k] for e in elements if e["valeurs"][k] is not None]
        v[k] = (round(sum(xs), 1) if k in CHAMPS_HEURES else sum(xs)) if xs else None
    ids = sorted(set().union(*(e["enseignant_ids"] for e in elements))) if elements else []
    ajuste = any(e["effectif_ajuste"] for e in elements)
    effectif = sum(e["valeurs"]["effectif"] or 0 for e in elements) if ajuste else len(ids)
    ecart = sum((e["valeurs"]["effectif"] or 0) - (e["valeurs"]["en_poste"] or 0) for e in elements)
    v["effectif"], v["en_poste"] = effectif, max(0, effectif - max(0, ecart))
    cs = [e["composes"] for e in elements if e["composes"] is not None]
    rs = [e["reussis"] for e in elements if e["reussis"] is not None]
    composes, reussis = (sum(cs) if cs else None), (sum(rs) if rs else None)
    return {"valeurs": v, "taux": _taux(v, composes, reussis), "composes": composes, "reussis": reussis,
            "enseignant_ids": ids, "effectif_ajuste": ajuste}


def _animateurs(etablissement_id):
    """{matiere_id: Enseignant}"""
    return {a.matiere_id: a.enseignant for a in AnimateurMatiere.query.filter_by(etablissement_id=etablissement_id).all()}


def calculer(etablissement, annee, trimestres, trimestre, matiere_ids=None, cles=None, resultats=None,
             avec_resultats=False):
    """Fiches du trimestre, calculées : liste de dicts (voir _fiche).
    resultats : {mc: [notes, réussies]} déjà connus (bilan) ; sinon, avec_resultats
    les calcule pour les classes concernées."""
    fiches, avec_filieres = perimetre(etablissement.id, annee.id, matiere_ids)
    if cles is not None:
        fiches = {k: f for k, f in fiches.items() if k in cles}
    mc_ids = [mc.id for f in fiches.values() for n in f["niveaux"] for mc in n["mcs"]]
    dues, programmees, absences = _heures(annee, trimestres, trimestre, mc_ids)
    if resultats is None and avec_resultats:
        classes = {cid for f in fiches.values() for n in f["niveaux"] for cid in n["classes"]}
        resultats = resultats_classes(etablissement, annee, trimestre, sorted(classes))
    actuelles, precedentes = _saisies(etablissement.id, trimestres, trimestre,
                                      {k[0] for k in fiches} if matiere_ids is not None or cles is not None else None)
    animateurs = _animateurs(etablissement.id)
    out = []
    for (matiere_id, filiere_id), f in fiches.items():
        fiche = actuelles.get((matiere_id, filiere_id))
        anciennes = precedentes.get((matiere_id, filiere_id), [])
        sans_tp = fiche.sans_tp if fiche else (anciennes[0].sans_tp if anciennes else False)
        saisies = _lignes_par_niveau(fiche)
        anciennes_lignes = [_lignes_par_niveau(a) for a in anciennes]
        lignes = [_ligne(n, saisies.get(n["cle"]), [a[n["cle"]] for a in anciennes_lignes if n["cle"] in a],
                         dues, programmees, absences, resultats, sans_tp) for n in f["niveaux"]]
        complets = sum(1 for l in lignes if l["complete"])
        a_saisi = any(v is not None for l in lignes for v in l["saisies"].values())
        matiere, filiere = f["matiere"], f["filiere"]
        animateur = animateurs.get(matiere_id)
        out.append({
            "cle": cle_fiche(matiere_id, filiere_id),
            "matiere": {"id": matiere.id, "libelle": matiere.libelle,
                        "type_enseignement": matiere.type_enseignement or 'general'},
            "filiere": {"id": filiere.id, "code": filiere.code, "libelle": filiere.libelle or filiere.code,
                        "regroupement": filiere.regroupement} if filiere else None,
            "avec_filieres": avec_filieres,
            "animateur": {"id": animateur.id, "nom": _nom_enseignant(animateur),
                          "utilisateur_id": animateur.utilisateur_id} if animateur else None,
            "sans_tp": sans_tp,
            "lignes": lignes,
            "total": agreger(lignes),
            "nb_niveaux": len(lignes), "complets": complets,
            "etat": 'complete' if lignes and complets == len(lignes) else 'partielle' if a_saisi else 'vide',
            "modifie_par": fiche.modifie_par if fiche and a_saisi else None,
            "modifie_le": fiche.modifie_le.isoformat() if fiche and a_saisi and fiche.modifie_le else None,
        })
    return out


# ---------------------------------------------------------------------------
# Droits
# ---------------------------------------------------------------------------

def matieres_animees(enseignant_id):
    return {a.matiere_id for a in AnimateurMatiere.query.filter_by(enseignant_id=enseignant_id).all()}


def _verifier_droit(matiere_id, matieres_autorisees):
    if matieres_autorisees is not None and matiere_id not in matieres_autorisees:
        raise BilanErreur("Cette matière ne vous a pas été confiée", 403)


# ---------------------------------------------------------------------------
# Lecture
# ---------------------------------------------------------------------------

def _tri_liste(fiches):
    """Regroupées par matière (ordre alphabétique), filières dans leur ordre."""
    par_matiere = {}
    for f in fiches:
        par_matiere.setdefault(f["matiere"]["id"], []).append(f)
    return sorted(par_matiere.values(), key=lambda fs: fs[0]["matiere"]["libelle"].lower())


def lister(etablissement, trimestre_id, matieres_autorisees=None):
    annee, liste, trimestre = contexte(etablissement.id, trimestre_id)
    fiches = calculer(etablissement, annee, liste, trimestre, matieres_autorisees)
    matieres = []
    for fs in _tri_liste(fiches):
        m = fs[0]
        matieres.append({
            "matiere": m["matiere"], "animateur": m["animateur"],
            "completes": sum(1 for f in fs if f["etat"] == 'complete'), "total": len(fs),
            "fiches": [{k: f[k] for k in ("cle", "filiere", "etat", "nb_niveaux", "complets", "modifie_le", "modifie_par")}
                       | {"niveaux": [l["libelle"] for l in f["lignes"]],
                          "a_remplir": sum(1 for l in f["lignes"] if not l["complete"])} for f in fs],
        })
    return {
        "annee": {"id": annee.id, "libelle": annee.libelle},
        "trimestre": {"id": trimestre.id, "libelle": trimestre.libelle},
        "avec_filieres": bool(fiches) and fiches[0]["avec_filieres"],
        "matieres": matieres,
        "resume": {"completes": sum(1 for f in fiches if f["etat"] == 'complete'), "total": len(fiches)},
    }


def document(etablissement, trimestre_id, matieres_autorisees=None):
    """-> (année, trimestre, fiches avec la réussite des élèves) pour le document Word."""
    annee, liste, trimestre = contexte(etablissement.id, trimestre_id)
    fiches = calculer(etablissement, annee, liste, trimestre, matieres_autorisees, avec_resultats=True)
    if not fiches:
        raise BilanErreur("Aucune fiche de suivi pour ce trimestre", 404)
    return ({"id": annee.id, "libelle": annee.libelle}, {"id": trimestre.id, "libelle": trimestre.libelle}, fiches)


def _cle_requete(data):
    try:
        matiere_id = int(data.get("matiere_id"))
        filiere_id = int(data.get("filiere_id") or 0) or None
    except (TypeError, ValueError):
        raise BilanErreur("Fiche invalide")
    return matiere_id, filiere_id


def detail(etablissement, data, matieres_autorisees=None, avec_resultats=True):
    """Une fiche, avec les fiches voisines (navigation) et l'en-tête de l'annexe."""
    matiere_id, filiere_id = _cle_requete(data)
    _verifier_droit(matiere_id, matieres_autorisees)
    annee, liste, trimestre = contexte(etablissement.id, int(data.get("trimestre_id") or 0))
    fiches = calculer(etablissement, annee, liste, trimestre, matieres_autorisees, cles={(matiere_id, filiere_id)},
                      avec_resultats=avec_resultats)
    if not fiches:
        raise BilanErreur("Fiche introuvable : cette matière n'est pas enseignée dans cette filière", 404)
    fiche = fiches[0]
    # Voisines, dans l'ordre de la liste.
    perim, _ = perimetre(etablissement.id, annee.id, matieres_autorisees)
    matieres = {}
    for (m, f), p in perim.items():
        matieres.setdefault(m, []).append((m, f, p))
    ordre = [x for fs in sorted(matieres.values(), key=lambda fs: fs[0][2]["matiere"].libelle.lower()) for x in fs]
    i = next((i for i, (m, f, _) in enumerate(ordre) if (m, f) == (matiere_id, filiere_id)), 0)

    def voisine(j):
        if 0 <= j < len(ordre):
            m, f, p = ordre[j]
            return {"matiere_id": m, "filiere_id": f, "matiere": p["matiere"].libelle,
                    "filiere": p["filiere"].code if p["filiere"] else None}
        return None

    fiche.update({
        "annee": {"id": annee.id, "libelle": annee.libelle},
        "trimestre": {"id": trimestre.id, "libelle": trimestre.libelle, "rang": liste.index(trimestre) + 1},
        "etablissement": etablissement.nom,
        "precedente": voisine(i - 1), "suivante": voisine(i + 1), "position": i + 1, "nb_fiches": len(ordre),
        "avec_resultats": avec_resultats and bool(trimestre.sequences),
    })
    return fiche


# ---------------------------------------------------------------------------
# Saisie
# ---------------------------------------------------------------------------

def _valeur(champ, brute):
    if brute in (None, ''):
        return None
    try:
        if champ in CHAMPS_HEURES:
            v = round(float(str(brute).replace(',', '.')), 1)
            maxi = MAXI_HEURES
        else:
            f = float(str(brute).replace(',', '.'))
            if f != int(f):
                raise ValueError
            v, maxi = int(f), MAXI_NOMBRE
    except (TypeError, ValueError):
        raise BilanErreur("Nombre d'heures invalide" if champ in CHAMPS_HEURES else "Nombre entier attendu")
    if v < 0 or v > maxi:
        raise BilanErreur(f"Valeur hors limites (0 à {maxi})")
    return v


def _fiche_modele(etablissement_id, trimestre_id, matiere_id, filiere_id, creer=True):
    fiche = FicheSuivi.query.filter_by(trimestre_id=trimestre_id, matiere_id=matiere_id, filiere_id=filiere_id).first()
    if fiche is None and creer:
        fiche = FicheSuivi(etablissement_id=etablissement_id, trimestre_id=trimestre_id, matiere_id=matiere_id,
                           filiere_id=filiere_id, sans_tp=False)
        db.session.add(fiche)
    return fiche


def _scope_fiche(etablissement, data, matieres_autorisees):
    matiere_id, filiere_id = _cle_requete(data)
    _verifier_droit(matiere_id, matieres_autorisees)
    annee, _, trimestre = contexte(etablissement.id, int(data.get("trimestre_id") or 0))
    perim, _ = perimetre(etablissement.id, annee.id, {matiere_id})
    p = perim.get((matiere_id, filiere_id))
    if p is None:
        raise BilanErreur("Fiche introuvable : cette matière n'est pas enseignée dans cette filière", 404)
    return trimestre, matiere_id, filiere_id, p


def enregistrer(etablissement, data, auteur, matieres_autorisees=None):
    """Une case : {trimestre_id, matiere_id, filiere_id, niveau_cle, champ, valeur|null}.
    valeur null : la case reprend la valeur proposée. -> fiche recalculée (sans les résultats)."""
    trimestre, matiere_id, filiere_id, p = _scope_fiche(etablissement, data, matieres_autorisees)
    champ, niveau_cle = data.get("champ"), data.get("niveau_cle")
    if champ not in CHAMPS_FICHE:
        raise BilanErreur("Case inconnue")
    if niveau_cle not in {n["cle"] for n in p["niveaux"]}:
        raise BilanErreur("Ce niveau n'est pas sur la fiche")
    valeur = _valeur(champ, data.get("valeur"))
    fiche = _fiche_modele(etablissement.id, trimestre.id, matiere_id, filiere_id)
    if champ in CHAMPS_TP and fiche.sans_tp:
        raise BilanErreur("Cette matière est marquée « Pas de TP »")
    ligne = next((l for l in fiche.lignes if l.niveau_cle == niveau_cle), None)
    if ligne is None:
        ligne = FicheSuiviLigne(niveau_cle=niveau_cle)
        fiche.lignes.append(ligne)
    setattr(ligne, champ, valeur)
    fiche.modifie_par = auteur
    db.session.flush()

    resultat = detail(etablissement, {**data, "filiere_id": filiere_id}, matieres_autorisees, avec_resultats=False)
    l = next(l for l in resultat["lignes"] if l["cle"] == niveau_cle)
    for partie, tout, lib_partie, lib_tout in INCLUSIONS:
        if champ in (partie, tout) and l["valeurs"][partie] is not None and l["valeurs"][tout] is not None \
                and l["valeurs"][partie] > l["valeurs"][tout]:
            db.session.rollback()
            raise BilanErreur(f"{lib_partie} ({l['valeurs'][partie]}) ne peuvent pas dépasser {lib_tout}"
                              f" ({l['valeurs'][tout]}) — {l['libelle']}.")
    db.session.commit()
    return resultat


def enregistrer_sans_tp(etablissement, data, auteur, matieres_autorisees=None):
    trimestre, matiere_id, filiere_id, _ = _scope_fiche(etablissement, data, matieres_autorisees)
    fiche = _fiche_modele(etablissement.id, trimestre.id, matiere_id, filiere_id)
    fiche.sans_tp = bool(data.get("sans_tp"))
    if fiche.sans_tp:
        for l in fiche.lignes:
            for k in CHAMPS_TP:
                setattr(l, k, None)
    fiche.modifie_par = auteur
    db.session.commit()
    return detail(etablissement, {**data, "filiere_id": filiere_id}, matieres_autorisees, avec_resultats=False)


# ---------------------------------------------------------------------------
# Suivi (étape du bilan) et relance des animateurs
# ---------------------------------------------------------------------------

def suivi(etablissement, annee, trimestres_annee, trimestre, fiches=None):
    """{total, completes, manquants: [animateur, fiches à finir], sans_animateur}."""
    if fiches is None:
        fiches = calculer(etablissement, annee, trimestres_annee, trimestre)
    par_animateur, sans_animateur = {}, 0
    for f in fiches:
        if f["etat"] == 'complete':
            continue
        a = f["animateur"]
        if a is None:
            sans_animateur += 1
            continue
        m = par_animateur.setdefault(a["id"], {"enseignant_id": a["id"], "nom": a["nom"],
                                               "utilisateur_id": a["utilisateur_id"], "manquantes": 0})
        m["manquantes"] += 1
    return {"total": len(fiches), "completes": sum(1 for f in fiches if f["etat"] == 'complete'),
            "manquants": sorted(par_animateur.values(), key=lambda m: m["nom"]), "sans_animateur": sans_animateur}


def relancer(etablissement, trimestre_id):
    """Notifie les animateurs dont des fiches du trimestre sont incomplètes
    (une relance par jour au plus). -> {relances, sans_compte, sans_animateur}."""
    annee, liste, trimestre = contexte(etablissement.id, trimestre_id)
    s = suivi(etablissement, annee, liste, trimestre)
    cle = f"fiche_suivi|{trimestre.id}|{date.today().isoformat()}"
    deja = {u for (u,) in db.session.query(Notification.utilisateur_id).filter(
        Notification.etablissement_id == etablissement.id, Notification.cle == cle).all()}
    n = 0
    for m in s["manquants"]:
        if not m["utilisateur_id"] or m["utilisateur_id"] in deja:
            continue
        pluriel = m["manquantes"] > 1
        db.session.add(Notification(
            etablissement_id=etablissement.id, utilisateur_id=m["utilisateur_id"], role='Enseignant',
            type='relance_fiche_suivi', niveau='alerte', lien='/fiches-suivi', cle=cle,
            titre=f"Fiches de suivi du {trimestre.libelle} à compléter",
            message=f"Le bilan pédagogique du {trimestre.libelle} est en préparation. "
                    f"{m['manquantes']} fiche{'s' if pluriel else ''} de suivi "
                    f"{'restent' if pluriel else 'reste'} à compléter."))
        n += 1
    db.session.commit()
    return {"relances": n, "sans_compte": sum(1 for m in s["manquants"] if not m["utilisateur_id"]),
            "sans_animateur": s["sans_animateur"]}


# ---------------------------------------------------------------------------
# Animateurs pédagogiques (configuration, chef d'établissement)
# ---------------------------------------------------------------------------

def _matieres_enseignees(etablissement_id):
    ids = {mc.matiere_id for mc in liens_etablissement(etablissement_id)}
    return sorted(Matiere.query.filter(Matiere.id.in_(ids or {0})).all(), key=lambda m: m.libelle.lower())


def animateurs(etablissement_id):
    matieres = _matieres_enseignees(etablissement_id)
    par_ens = defaultdict(list)
    affectees = set()
    libelles = {m.id: m.libelle for m in matieres}
    for a in AnimateurMatiere.query.filter_by(etablissement_id=etablissement_id).all():
        par_ens[a.enseignant_id].append(a.matiere_id)
        affectees.add(a.matiere_id)
    enseignants = Enseignant.query.filter_by(etablissement_id=etablissement_id).order_by(
        Enseignant.nom, Enseignant.prenom).all()
    noms = {e.id: _nom_enseignant(e) for e in enseignants}
    return {
        "animateurs": sorted(({"enseignant_id": eid, "nom": noms.get(eid, '—'),
                               "matieres": sorted(({"id": m, "libelle": libelles.get(m, '—')} for m in ms),
                                                  key=lambda x: x["libelle"].lower())}
                              for eid, ms in par_ens.items()), key=lambda a: a["nom"]),
        "matieres": [{"id": m.id, "libelle": m.libelle, "animee": m.id in affectees} for m in matieres],
        "sans_animateur": [{"id": m.id, "libelle": m.libelle} for m in matieres if m.id not in affectees],
        "enseignants": [{"id": e.id, "nom": noms[e.id]} for e in enseignants],
    }


def designer(etablissement_id, enseignant_id, matiere_ids):
    """Confie exactement ces matières à cet enseignant (une matière déjà
    confiée à un autre animateur lui est retirée)."""
    enseignant = Enseignant.query.filter_by(id=enseignant_id, etablissement_id=etablissement_id).first()
    if not enseignant:
        raise BilanErreur("Enseignant introuvable", 404)
    if not isinstance(matiere_ids, list):
        raise BilanErreur("Liste des matières attendue")
    valides = {m.id for m in _matieres_enseignees(etablissement_id)}
    try:
        voulues = {int(m) for m in matiere_ids}
    except (TypeError, ValueError):
        raise BilanErreur("Matière invalide")
    if voulues - valides:
        raise BilanErreur("Matière introuvable ou non enseignée dans l'établissement")
    if not voulues:
        raise BilanErreur("Choisissez au moins une matière")
    existantes = AnimateurMatiere.query.filter(AnimateurMatiere.etablissement_id == etablissement_id).all()
    for a in existantes:
        if a.enseignant_id == enseignant.id and a.matiere_id not in voulues:
            db.session.delete(a)
        elif a.matiere_id in voulues and a.enseignant_id != enseignant.id:
            a.enseignant_id = enseignant.id
    deja = {a.matiere_id for a in existantes if a.matiere_id in voulues}
    for m in voulues - deja:
        db.session.add(AnimateurMatiere(etablissement_id=etablissement_id, matiere_id=m, enseignant_id=enseignant.id))
    db.session.commit()


def retirer(etablissement_id, enseignant_id):
    AnimateurMatiere.query.filter_by(etablissement_id=etablissement_id, enseignant_id=enseignant_id).delete()
    db.session.commit()
