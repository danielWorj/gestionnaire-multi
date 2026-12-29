import json
from datetime import datetime

from extensions import db


# ---------------------------------------------------------------------------
# Bilan pédagogique trimestriel (cf. services/bilan_services.py).
#
# Chaque donnée est saisie dans l'espace de celui qui la connaît :
#   - AnimateurMatiere : le chef d'établissement confie des matières à un
#     animateur pédagogique (un enseignant, qui ne les enseigne pas forcément) ;
#   - FicheSuivi / FicheSuiviLigne : fiche de suivi pédagogique (Annexe
#     n°01) d'une matière dans une filière pour un trimestre, une ligne par
#     niveau ; remplie par l'animateur (ou le censeur, le chef d'établissement).
#     Le bilan en reprend les totaux ;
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


class AnimateurMatiere(db.Model):
    """Matière confiée à un animateur pédagogique (une matière : un animateur)."""
    __tablename__ = 'animateur_matiere'

    id = db.Column(db.Integer, primary_key=True)
    etablissement_id = db.Column(db.Integer, db.ForeignKey('etablissement.id'), nullable=False)
    matiere_id = db.Column(db.Integer, db.ForeignKey('matiere.id'), nullable=False)
    enseignant_id = db.Column(db.Integer, db.ForeignKey('enseignant.id'), nullable=False)

    enseignant = db.relationship('Enseignant')
    matiere = db.relationship('Matiere')

    __table_args__ = (db.UniqueConstraint('etablissement_id', 'matiere_id', name='uq_animateur_matiere'),)


# Champs saisis sur une ligne de fiche (None : non saisi -> valeur proposée).
CHAMPS_HEURES = ('heures_dues', 'heures_faites')
CHAMPS_PREVUS = ('lecons_prevues', 'lecons_dig_prevues', 'tp_prevus', 'tp_dig_prevus')
CHAMPS_FAITS = ('lecons_faites', 'lecons_dig_faites', 'tp_faits', 'tp_dig_faits')
CHAMPS_EFFECTIFS = ('effectif', 'en_poste')
CHAMPS_FICHE = CHAMPS_HEURES + CHAMPS_PREVUS + CHAMPS_FAITS + CHAMPS_EFFECTIFS


class FicheSuivi(db.Model):
    """Fiche de suivi d'une matière dans une filière (aucune : filiere_id NULL) pour un trimestre."""
    __tablename__ = 'fiche_suivi'

    id = db.Column(db.Integer, primary_key=True)
    etablissement_id = db.Column(db.Integer, db.ForeignKey('etablissement.id'), nullable=False)
    trimestre_id = db.Column(db.Integer, db.ForeignKey('trimestre.id'), nullable=False)
    matiere_id = db.Column(db.Integer, db.ForeignKey('matiere.id'), nullable=False)
    filiere_id = db.Column(db.Integer, db.ForeignKey('filiere.id'), nullable=True)
    sans_tp = db.Column(db.Boolean, nullable=False, default=False)
    modifie_par = db.Column(db.String(150), nullable=True)
    modifie_le = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    lignes = db.relationship('FicheSuiviLigne', backref='fiche', cascade='all, delete-orphan')

    __table_args__ = (
        db.UniqueConstraint('trimestre_id', 'matiere_id', 'filiere_id', name='uq_fiche_suivi'),
        db.Index('ix_fiche_suivi_etab_trimestre', 'etablissement_id', 'trimestre_id'),
    )


class FicheSuiviLigne(db.Model):
    """Une ligne (un niveau de la filière) d'une fiche de suivi."""
    __tablename__ = 'fiche_suivi_ligne'

    id = db.Column(db.Integer, primary_key=True)
    fiche_id = db.Column(db.Integer, db.ForeignKey('fiche_suivi.id'), nullable=False)
    niveau_cle = db.Column(db.String(120), nullable=False)
    heures_dues = db.Column(db.Numeric(7, 1), nullable=True)
    heures_faites = db.Column(db.Numeric(7, 1), nullable=True)
    lecons_prevues = db.Column(db.Integer, nullable=True)
    lecons_faites = db.Column(db.Integer, nullable=True)
    lecons_dig_prevues = db.Column(db.Integer, nullable=True)
    lecons_dig_faites = db.Column(db.Integer, nullable=True)
    tp_prevus = db.Column(db.Integer, nullable=True)
    tp_faits = db.Column(db.Integer, nullable=True)
    tp_dig_prevus = db.Column(db.Integer, nullable=True)
    tp_dig_faits = db.Column(db.Integer, nullable=True)
    effectif = db.Column(db.Integer, nullable=True)
    en_poste = db.Column(db.Integer, nullable=True)

    __table_args__ = (db.UniqueConstraint('fiche_id', 'niveau_cle', name='uq_fiche_suivi_ligne'),)

    def saisies(self):
        out = {}
        for k in CHAMPS_FICHE:
            v = getattr(self, k)
            out[k] = float(v) if k in CHAMPS_HEURES and v is not None else v
        return out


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
