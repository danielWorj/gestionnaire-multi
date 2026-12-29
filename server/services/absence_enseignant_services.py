"""Absences des enseignants, saisies par le censeur, le surveillant ou le
chef d'établissement.

On choisit une date et un enseignant : ses cours de ce jour sont tirés de
l'emploi du temps et il suffit de cocher ceux qu'il a manqués (une durée
libre reste possible pour un cours hors emploi du temps). Une ligne est
enregistrée par cours manqué, ce qui permet d'imputer les heures à la bonne
matière-classe dans la synthèse du bilan (heures faites, assiduité).
"""
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

from extensions import db
from models.bilan_models import AbsenceEnseignant
from models.emploi_du_temps_models import CreneauHoraire, Horaire, JOURS_SEMAINE
from models.pedagogie_models import Enseignant, MatiereClasse
from models.structure_models import AnneeScolaire, Classe, Trimestre, cle_trimestre
from services.bulletin_services import classe_nom_court
from services.bilan_services import BilanErreur, _duree_heures, _nom_enseignant, heures_par_mc


def _annee(etablissement_id, annee_id):
    annee = AnneeScolaire.query.filter_by(id=annee_id, etablissement_id=etablissement_id).first() if annee_id else None
    if not annee:
        raise BilanErreur("Année scolaire introuvable", 404)
    return annee


def _enseignant(etablissement_id, enseignant_id):
    e = Enseignant.query.filter_by(id=enseignant_id, etablissement_id=etablissement_id).first() if enseignant_id else None
    if not e:
        raise BilanErreur("Enseignant introuvable", 404)
    return e


def _date(valeur):
    try:
        return date.fromisoformat(valeur)
    except (TypeError, ValueError):
        raise BilanErreur("Date invalide (AAAA-MM-JJ)")


def _libelle_mc(mc):
    return f"{classe_nom_court(mc.classe) if mc.classe else '—'} · {mc.matiere.libelle if mc.matiere else '—'}"


def cours_du_jour(etablissement_id, annee_id, enseignant_id, jour):
    """Cours de l'enseignant ce jour-là d'après l'emploi du temps, avec ceux déjà signalés."""
    annee = _annee(etablissement_id, annee_id)
    enseignant = _enseignant(etablissement_id, enseignant_id)
    d = _date(jour)
    liens = MatiereClasse.query.filter_by(enseignant_id=enseignant.id).all()
    mc_par_id = {mc.id: mc for mc in liens}
    cours = []
    if d.weekday() < len(JOURS_SEMAINE) and mc_par_id:
        horaires = Horaire.query.filter(Horaire.annee_scolaire_id == annee.id,
                                        Horaire.matiere_classe_id.in_(mc_par_id.keys()),
                                        Horaire.jour_semaine == JOURS_SEMAINE[d.weekday()]).all()
        for h in sorted(horaires, key=lambda h: h.creneau.heure_debut if h.creneau else datetime.min.time()):
            mc = mc_par_id[h.matiere_classe_id]
            cours.append({
                "matiere_classe_id": mc.id, "creneau_id": h.creneau_id, "libelle": _libelle_mc(mc),
                "horaire": (f"{h.creneau.heure_debut.strftime('%Hh%M')} – {h.creneau.heure_fin.strftime('%Hh%M')}"
                            .replace('h00', 'h') if h.creneau else ''),
                "heures": round(_duree_heures(h.creneau), 2),
            })
    deja = AbsenceEnseignant.query.filter_by(enseignant_id=enseignant.id, date=d).all()
    signales = {(a.matiere_classe_id, a.creneau_id) for a in deja}
    for c in cours:
        c["deja_signale"] = (c["matiere_classe_id"], c["creneau_id"]) in signales
    return {
        "enseignant": {"id": enseignant.id, "nom": _nom_enseignant(enseignant)},
        "date": d.isoformat(), "jour": JOURS_SEMAINE[d.weekday()] if d.weekday() < 6 else 'Dimanche',
        "cours": cours,
        "matieres_classe": [{"id": mc.id, "libelle": _libelle_mc(mc)} for mc in
                            sorted(liens, key=lambda m: _libelle_mc(m).lower())],
    }


def signaler(etablissement_id, data, auteur):
    annee = _annee(etablissement_id, data.get('annee_scolaire_id'))
    enseignant = _enseignant(etablissement_id, data.get('enseignant_id'))
    d = _date(data.get('date'))
    cours = data.get('cours')
    if not isinstance(cours, list) or not cours:
        raise BilanErreur("Cochez au moins un cours manqué")
    justifiee = bool(data.get('justifiee'))
    motif = (data.get('motif') or '').strip()[:255] or None
    mcs = {mc.id: mc for mc in MatiereClasse.query.filter_by(enseignant_id=enseignant.id).all()}
    creees = []
    for c in cours:
        mc = mcs.get(c.get('matiere_classe_id'))
        if not mc:
            raise BilanErreur("Ce cours n'appartient pas à cet enseignant")
        creneau_id = c.get('creneau_id')
        if creneau_id is not None:
            creneau = CreneauHoraire.query.filter_by(id=creneau_id, etablissement_id=etablissement_id).first()
            if not creneau:
                raise BilanErreur("Créneau introuvable")
            heures = _duree_heures(creneau)
            if AbsenceEnseignant.query.filter_by(enseignant_id=enseignant.id, date=d, matiere_classe_id=mc.id,
                                                 creneau_id=creneau_id).first():
                continue
        else:
            try:
                heures = float(c.get('heures'))
            except (TypeError, ValueError):
                raise BilanErreur("Durée invalide")
        if not 0 < heures <= 12:
            raise BilanErreur("Durée invalide (de 0 à 12 heures)")
        a = AbsenceEnseignant(etablissement_id=etablissement_id, annee_scolaire_id=annee.id, enseignant_id=enseignant.id,
                              matiere_classe_id=mc.id, creneau_id=creneau_id, date=d,
                              heures=Decimal(str(round(heures, 2))), justifiee=justifiee, motif=motif, signale_par=auteur)
        db.session.add(a)
        creees.append(a)
    db.session.commit()
    return {"creees": len(creees), "heures": round(sum(float(a.heures) for a in creees), 2)}


def supprimer(etablissement_id, absence_id):
    a = AbsenceEnseignant.query.filter_by(id=absence_id, etablissement_id=etablissement_id).first()
    if not a:
        raise BilanErreur("Absence introuvable", 404)
    db.session.delete(a)
    db.session.commit()


def modifier(etablissement_id, absence_id, data):
    a = AbsenceEnseignant.query.filter_by(id=absence_id, etablissement_id=etablissement_id).first()
    if not a:
        raise BilanErreur("Absence introuvable", 404)
    if 'justifiee' in data:
        a.justifiee = bool(data['justifiee'])
    if 'motif' in data:
        a.motif = (data.get('motif') or '').strip()[:255] or None
    db.session.commit()


def recapitulatif(etablissement_id, annee_id, trimestre_id=None):
    """Par enseignant : heures programmées sur la période, heures d'absence,
    dont justifiées, taux de présence ; et la liste des absences de la période."""
    annee = _annee(etablissement_id, annee_id)
    trimestres = sorted(Trimestre.query.filter_by(annee_scolaire_id=annee.id).all(), key=cle_trimestre)
    trimestre = next((t for t in trimestres if t.id == trimestre_id), None) if trimestre_id else None

    q = AbsenceEnseignant.query.filter_by(etablissement_id=etablissement_id, annee_scolaire_id=annee.id)
    if trimestre:
        if trimestre.date_debut:
            q = q.filter(AbsenceEnseignant.date >= trimestre.date_debut)
        if trimestre.date_fin:
            q = q.filter(AbsenceEnseignant.date <= trimestre.date_fin)
    absences = q.order_by(AbsenceEnseignant.date.desc(), AbsenceEnseignant.id.desc()).all()

    liens = (MatiereClasse.query.join(Classe, Classe.id == MatiereClasse.classe_id)
             .filter(Classe.etablissement_id == etablissement_id).all())
    programmees_periode = defaultdict(float)
    if trimestres:
        ref = trimestre or trimestres[-1]
        _, cumul, _ = heures_par_mc(annee, trimestres, ref, [mc.id for mc in liens])
        if trimestre and trimestres.index(trimestre) > 0:
            _, avant, _ = heures_par_mc(annee, trimestres, trimestres[trimestres.index(trimestre) - 1],
                                        [mc.id for mc in liens])
        else:
            avant = {}
        for mc in liens:
            programmees_periode[mc.enseignant_id] += cumul.get(mc.id, 0) - avant.get(mc.id, 0)

    totaux = defaultdict(lambda: [0.0, 0.0])
    for a in absences:
        totaux[a.enseignant_id][0] += float(a.heures)
        if a.justifiee:
            totaux[a.enseignant_id][1] += float(a.heures)
    ids = set(programmees_periode) | set(totaux)
    enseignants = {e.id: e for e in Enseignant.query.filter(Enseignant.id.in_(ids or {0})).all()}
    recap = []
    for i in ids:
        prog = programmees_periode.get(i, 0)
        abs_h, just = totaux[i] if i in totaux else (0.0, 0.0)
        recap.append({"enseignant_id": i, "nom": _nom_enseignant(enseignants.get(i)), "programmees": round(prog, 1),
                      "absences": round(abs_h, 1), "justifiees": round(just, 1),
                      "presence": round(100 * (prog - abs_h) / prog, 1) if prog else None})
    recap.sort(key=lambda r: (r["presence"] if r["presence"] is not None else 101, r["nom"]))
    return {
        "trimestres": [{"id": t.id, "libelle": t.libelle,
                        "date_debut": t.date_debut.isoformat() if t.date_debut else None,
                        "date_fin": t.date_fin.isoformat() if t.date_fin else None} for t in trimestres],
        "trimestre_id": trimestre.id if trimestre else None,
        "recapitulatif": recap,
        "absences": [{
            "id": a.id, "date": a.date.isoformat(), "enseignant_id": a.enseignant_id,
            "enseignant": _nom_enseignant(a.enseignant), "cours": _libelle_mc(a.matiere_classe),
            "horaire": (f"{a.creneau.heure_debut.strftime('%Hh%M')}-{a.creneau.heure_fin.strftime('%Hh%M')}"
                        .replace('h00', 'h') if a.creneau else None),
            "heures": float(a.heures), "justifiee": a.justifiee, "motif": a.motif, "signale_par": a.signale_par,
        } for a in absences[:300]],
    }


def enseignants(etablissement_id):
    return [{"id": e.id, "nom": _nom_enseignant(e)}
            for e in Enseignant.query.filter_by(etablissement_id=etablissement_id)
            .order_by(Enseignant.nom, Enseignant.prenom).all()]
