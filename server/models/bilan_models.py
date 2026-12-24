import json
from datetime import datetime

from extensions import db


# ---------------------------------------------------------------------------
# Bilan pédagogique trimestriel (cf. services/bilan_services.py).
#
# Chaque donnée est saisie dans l'espace de celui qui la connaît :
#   - ProgressionPrevue / ProgressionSequence : l'enseignant (ou le
#     surveillant, le censeur, le chef d'établissement) déclare les leçons et
#     TP prévus pour l'année, puis ceux faits pendant chaque séquence ;
#   - AbsenceEnseignant : le censeur ou le surveillant signale les cours
#     manqués par un enseignant (heures tirées de l'emploi du temps) ;
#   - SanctionConseil : blâmes et avertissements (travail, conduite)
#     décidés en conseil de classe pour un trimestre ;
#   - JourNonTravaille : jours fériés et congés, retirés des heures dues ;
#   - BilanTrimestre : ce qui est propre au document (style du commentaire,
#     textes retouchés, heures dues corrigées, avis du chef d'établissement).
# Les tables sont auditées automatiquement (services/audit_services.py).
# ---------------------------------------------------------------------------

SANCTIONS = ('avertissement', 'blame')
TYPES_ENSEIGNEMENT = ('general', 'professionnel')


class ProgressionPrevue(db.Model):
    """Leçons et TP prévus sur l'année pour une matière-classe."""
    __tablename__ = 'progression_prevue'

    id = db.Column(db.Integer, primary_key=True)
    matiere_classe_id = db.Column(db.Integer, db.ForeignKey('matiere_classe.id'), nullable=False)
    annee_scolaire_id = db.Column(db.Integer, db.ForeignKey('annee_scolaire.id'), nullable=False)
    lecons = db.Column(db.Integer, nullable=False, default=0)
    lecons_digitalisees = db.Column(db.Integer, nullable=False, default=0)
    tp = db.Column(db.Integer, nullable=False, default=0)
    tp_digitalises = db.Column(db.Integer, nullable=False, default=0)
    modifie_le = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('matiere_classe_id', 'annee_scolaire_id', name='uq_progression_prevue'),
    )

    def valeurs(self):
        return {k: getattr(self, k) for k in ('lecons', 'lecons_digitalisees', 'tp', 'tp_digitalises')}


class ProgressionSequence(db.Model):
    """Leçons et TP faits pendant une séquence pour une matière-classe."""
    __tablename__ = 'progression_sequence'

    id = db.Column(db.Integer, primary_key=True)
    matiere_classe_id = db.Column(db.Integer, db.ForeignKey('matiere_classe.id'), nullable=False)
    sequence_id = db.Column(db.Integer, db.ForeignKey('sequence.id'), nullable=False)
    lecons = db.Column(db.Integer, nullable=False, default=0)
    lecons_digitalisees = db.Column(db.Integer, nullable=False, default=0)
    tp = db.Column(db.Integer, nullable=False, default=0)
    tp_digitalises = db.Column(db.Integer, nullable=False, default=0)
    modifie_le = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('matiere_classe_id', 'sequence_id', name='uq_progression_sequence'),
    )

    def valeurs(self):
        return {k: getattr(self, k) for k in ('lecons', 'lecons_digitalisees', 'tp', 'tp_digitalises')}


class AbsenceEnseignant(db.Model):
    """Un cours manqué par un enseignant (une ligne par cours : la
    matière-classe et le créneau de l'emploi du temps, ou une durée libre)."""
    __tablename__ = 'absence_enseignant'

    id = db.Column(db.Integer, primary_key=True)
    etablissement_id = db.Column(db.Integer, db.ForeignKey('etablissement.id'), nullable=False)
    annee_scolaire_id = db.Column(db.Integer, db.ForeignKey('annee_scolaire.id'), nullable=False)
    enseignant_id = db.Column(db.Integer, db.ForeignKey('enseignant.id'), nullable=False)
    matiere_classe_id = db.Column(db.Integer, db.ForeignKey('matiere_classe.id'), nullable=False)
    creneau_id = db.Column(db.Integer, db.ForeignKey('creneau_horaire.id'), nullable=True)
    date = db.Column(db.Date, nullable=False)
    heures = db.Column(db.Numeric(4, 2), nullable=False)
    justifiee = db.Column(db.Boolean, nullable=False, default=False)
    motif = db.Column(db.String(255), nullable=True)
    signale_par = db.Column(db.String(150), nullable=True)
    cree_le = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        db.Index('ix_absence_enseignant_etab_annee', 'etablissement_id', 'annee_scolaire_id'),
        db.Index('ix_absence_enseignant_enseignant', 'enseignant_id', 'date'),
    )

    enseignant = db.relationship('Enseignant', lazy=True)
    matiere_classe = db.relationship('MatiereClasse', lazy=True)
    creneau = db.relationship('CreneauHoraire', lazy=True)


class SanctionConseil(db.Model):
    """Sanctions décidées en conseil de classe pour un élève et un trimestre.
    La ligne existe dès que le conseil a validé les sanctions de la classe
    (valeurs None : aucune sanction)."""
    __tablename__ = 'sanction_conseil'

    id = db.Column(db.Integer, primary_key=True)
    inscription_id = db.Column(db.Integer, db.ForeignKey('inscription.id'), nullable=False)
    trimestre_id = db.Column(db.Integer, db.ForeignKey('trimestre.id'), nullable=False)
    travail = db.Column(db.String(15), nullable=True)
    conduite = db.Column(db.String(15), nullable=True)
    modifie_le = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('inscription_id', 'trimestre_id', name='uq_sanction_conseil'),
        db.CheckConstraint("travail IS NULL OR travail IN ('avertissement', 'blame')", name='ck_sanction_travail'),
        db.CheckConstraint("conduite IS NULL OR conduite IN ('avertissement', 'blame')", name='ck_sanction_conduite'),
    )


class JourNonTravaille(db.Model):
    """Jour férié ou de congé d'une année scolaire : aucun cours n'y est dû."""
    __tablename__ = 'jour_non_travaille'

    id = db.Column(db.Integer, primary_key=True)
    annee_scolaire_id = db.Column(db.Integer, db.ForeignKey('annee_scolaire.id'), nullable=False)
    date = db.Column(db.Date, nullable=False)
    libelle = db.Column(db.String(100), nullable=True)

    __table_args__ = (db.UniqueConstraint('annee_scolaire_id', 'date', name='uq_jour_non_travaille'),)

    def to_dict(self):
        return {'id': self.id, 'date': self.date.isoformat(), 'libelle': self.libelle}


def _json(texte, defaut):
    if not texte:
        return defaut
    try:
        return json.loads(texte)
    except ValueError:
        return defaut


class BilanTrimestre(db.Model):
    """Réglages et textes propres au bilan d'un trimestre."""
    __tablename__ = 'bilan_trimestre'

    id = db.Column(db.Integer, primary_key=True)
    etablissement_id = db.Column(db.Integer, db.ForeignKey('etablissement.id'), nullable=False)
    trimestre_id = db.Column(db.Integer, db.ForeignKey('trimestre.id'), nullable=False)
    # Commentaire des résultats : 'courant' | 'soutenu', formulation 0 | 1,
    # texte retouché à la main (None : texte généré).
    commentaire_style = db.Column(db.String(10), nullable=False, default='courant', server_default='courant')
    commentaire_formule = db.Column(db.Integer, nullable=False, default=0, server_default='0')
    commentaire_texte = db.Column(db.Text, nullable=True)
    # {cle_indicateur: texte retouché}
    analyse_textes = db.Column(db.Text, nullable=True)
    # {cle_ligne: {valeur, motif, par, le}} : heures dues corrigées.
    heures_corrigees = db.Column(db.Text, nullable=True)
    # Avis du chef d'établissement.
    avis_intro = db.Column(db.Text, nullable=True)
    avis_raisons = db.Column(db.Text, nullable=True)
    avis_mesures = db.Column(db.Text, nullable=True)
    modifie_le = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint('trimestre_id', name='uq_bilan_trimestre'),)

    def lire(self, champ, defaut):
        return _json(getattr(self, champ), defaut)

    def ecrire(self, champ, valeur):
        setattr(self, champ, json.dumps(valeur, ensure_ascii=False) if valeur not in (None, {}, []) else None)
