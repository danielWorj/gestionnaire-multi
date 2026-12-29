"""Fiches de suivi pédagogique (Annexe n°01) et animateurs pédagogiques

La progression ne se saisit plus par l'enseignant, classe par classe : un
animateur pédagogique, désigné par le chef d'établissement, remplit pour
chaque matière et chaque filière une fiche de suivi (une ligne par niveau).
Le bilan en reprend les totaux. Les anciennes tables de progression
(progression_prevue, progression_sequence) sont supprimées.

Revision ID: b7d3f1a9c524
Revises: a4c8e2f6b913
Create Date: 2026-12-29
"""
from alembic import op
import sqlalchemy as sa

revision = 'b7d3f1a9c524'
down_revision = 'a4c8e2f6b913'
branch_labels = None
depends_on = None

ENTIERS = ('lecons_prevues', 'lecons_faites', 'lecons_dig_prevues', 'lecons_dig_faites', 'tp_prevus', 'tp_faits',
           'tp_dig_prevus', 'tp_dig_faits', 'effectif', 'en_poste')
PROGRESSION = ('lecons', 'lecons_digitalisees', 'tp', 'tp_digitalises')


def upgrade():
    op.create_table(
        'animateur_matiere',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('etablissement_id', sa.Integer(), sa.ForeignKey('etablissement.id'), nullable=False),
        sa.Column('matiere_id', sa.Integer(), sa.ForeignKey('matiere.id'), nullable=False),
        sa.Column('enseignant_id', sa.Integer(), sa.ForeignKey('enseignant.id'), nullable=False),
        sa.UniqueConstraint('etablissement_id', 'matiere_id', name='uq_animateur_matiere'),
    )
    op.create_table(
        'fiche_suivi',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('etablissement_id', sa.Integer(), sa.ForeignKey('etablissement.id'), nullable=False),
        sa.Column('trimestre_id', sa.Integer(), sa.ForeignKey('trimestre.id'), nullable=False),
        sa.Column('matiere_id', sa.Integer(), sa.ForeignKey('matiere.id'), nullable=False),
        sa.Column('filiere_id', sa.Integer(), sa.ForeignKey('filiere.id'), nullable=True),
        sa.Column('sans_tp', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('modifie_par', sa.String(150), nullable=True),
        sa.Column('modifie_le', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('trimestre_id', 'matiere_id', 'filiere_id', name='uq_fiche_suivi'),
    )
    op.create_index('ix_fiche_suivi_etab_trimestre', 'fiche_suivi', ['etablissement_id', 'trimestre_id'])
    op.create_table(
        'fiche_suivi_ligne',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('fiche_id', sa.Integer(), sa.ForeignKey('fiche_suivi.id'), nullable=False),
        sa.Column('niveau_cle', sa.String(120), nullable=False),
        sa.Column('heures_dues', sa.Numeric(7, 1), nullable=True),
        sa.Column('heures_faites', sa.Numeric(7, 1), nullable=True),
        *[sa.Column(c, sa.Integer(), nullable=True) for c in ENTIERS],
        sa.UniqueConstraint('fiche_id', 'niveau_cle', name='uq_fiche_suivi_ligne'),
    )
    op.drop_table('progression_sequence')
    op.drop_table('progression_prevue')


def downgrade():
    op.create_table(
        'progression_prevue',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('matiere_classe_id', sa.Integer(), sa.ForeignKey('matiere_classe.id'), nullable=False),
        sa.Column('annee_scolaire_id', sa.Integer(), sa.ForeignKey('annee_scolaire.id'), nullable=False),
        *[sa.Column(c, sa.Integer(), nullable=False, server_default='0') for c in PROGRESSION],
        sa.Column('modifie_le', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('matiere_classe_id', 'annee_scolaire_id', name='uq_progression_prevue'),
    )
    op.create_table(
        'progression_sequence',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('matiere_classe_id', sa.Integer(), sa.ForeignKey('matiere_classe.id'), nullable=False),
        sa.Column('sequence_id', sa.Integer(), sa.ForeignKey('sequence.id'), nullable=False),
        *[sa.Column(c, sa.Integer(), nullable=False, server_default='0') for c in PROGRESSION],
        sa.Column('modifie_le', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('matiere_classe_id', 'sequence_id', name='uq_progression_sequence'),
    )
    op.drop_table('fiche_suivi_ligne')
    op.drop_index('ix_fiche_suivi_etab_trimestre', 'fiche_suivi')
    op.drop_table('fiche_suivi')
    op.drop_table('animateur_matiere')
