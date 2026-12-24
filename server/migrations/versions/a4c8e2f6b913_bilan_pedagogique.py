"""bilan pédagogique : filières, progressions, absences des enseignants,
sanctions du conseil de classe, jours non travaillés, réglages du bilan

Revision ID: a4c8e2f6b913
Revises: e2c7a9f4b856
Create Date: 2026-12-24 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a4c8e2f6b913'
down_revision = 'e2c7a9f4b856'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'filiere',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('etablissement_id', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(length=20), nullable=False),
        sa.Column('libelle', sa.String(length=150), nullable=True),
        sa.Column('regroupement', sa.String(length=50), nullable=True),
        sa.Column('ordre', sa.Integer(), nullable=False, server_default='0'),
        sa.ForeignKeyConstraint(['etablissement_id'], ['etablissement.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('etablissement_id', 'code', name='uq_filiere_etablissement'),
    )
    with op.batch_alter_table('classe') as batch:
        batch.add_column(sa.Column('filiere_id', sa.Integer(), nullable=True))
        batch.create_foreign_key('fk_classe_filiere', 'filiere', ['filiere_id'], ['id'])
    with op.batch_alter_table('matiere') as batch:
        batch.add_column(sa.Column('type_enseignement', sa.String(length=15), nullable=True))

    op.create_table(
        'progression_prevue',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('matiere_classe_id', sa.Integer(), nullable=False),
        sa.Column('annee_scolaire_id', sa.Integer(), nullable=False),
        sa.Column('lecons', sa.Integer(), nullable=False),
        sa.Column('lecons_digitalisees', sa.Integer(), nullable=False),
        sa.Column('tp', sa.Integer(), nullable=False),
        sa.Column('tp_digitalises', sa.Integer(), nullable=False),
        sa.Column('modifie_le', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['matiere_classe_id'], ['matiere_classe.id']),
        sa.ForeignKeyConstraint(['annee_scolaire_id'], ['annee_scolaire.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('matiere_classe_id', 'annee_scolaire_id', name='uq_progression_prevue'),
    )
    op.create_table(
        'progression_sequence',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('matiere_classe_id', sa.Integer(), nullable=False),
        sa.Column('sequence_id', sa.Integer(), nullable=False),
        sa.Column('lecons', sa.Integer(), nullable=False),
        sa.Column('lecons_digitalisees', sa.Integer(), nullable=False),
        sa.Column('tp', sa.Integer(), nullable=False),
        sa.Column('tp_digitalises', sa.Integer(), nullable=False),
        sa.Column('modifie_le', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['matiere_classe_id'], ['matiere_classe.id']),
        sa.ForeignKeyConstraint(['sequence_id'], ['sequence.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('matiere_classe_id', 'sequence_id', name='uq_progression_sequence'),
    )
    op.create_table(
        'absence_enseignant',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('etablissement_id', sa.Integer(), nullable=False),
        sa.Column('annee_scolaire_id', sa.Integer(), nullable=False),
        sa.Column('enseignant_id', sa.Integer(), nullable=False),
        sa.Column('matiere_classe_id', sa.Integer(), nullable=False),
        sa.Column('creneau_id', sa.Integer(), nullable=True),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('heures', sa.Numeric(4, 2), nullable=False),
        sa.Column('justifiee', sa.Boolean(), nullable=False),
        sa.Column('motif', sa.String(length=255), nullable=True),
        sa.Column('signale_par', sa.String(length=150), nullable=True),
        sa.Column('cree_le', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['etablissement_id'], ['etablissement.id']),
        sa.ForeignKeyConstraint(['annee_scolaire_id'], ['annee_scolaire.id']),
        sa.ForeignKeyConstraint(['enseignant_id'], ['enseignant.id']),
        sa.ForeignKeyConstraint(['matiere_classe_id'], ['matiere_classe.id']),
        sa.ForeignKeyConstraint(['creneau_id'], ['creneau_horaire.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_absence_enseignant_etab_annee', 'absence_enseignant', ['etablissement_id', 'annee_scolaire_id'])
    op.create_index('ix_absence_enseignant_enseignant', 'absence_enseignant', ['enseignant_id', 'date'])
    op.create_table(
        'sanction_conseil',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('inscription_id', sa.Integer(), nullable=False),
        sa.Column('trimestre_id', sa.Integer(), nullable=False),
        sa.Column('travail', sa.String(length=15), nullable=True),
        sa.Column('conduite', sa.String(length=15), nullable=True),
        sa.Column('modifie_le', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['inscription_id'], ['inscription.id']),
        sa.ForeignKeyConstraint(['trimestre_id'], ['trimestre.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('inscription_id', 'trimestre_id', name='uq_sanction_conseil'),
        sa.CheckConstraint("travail IS NULL OR travail IN ('avertissement', 'blame')", name='ck_sanction_travail'),
        sa.CheckConstraint("conduite IS NULL OR conduite IN ('avertissement', 'blame')", name='ck_sanction_conduite'),
    )
    op.create_table(
        'jour_non_travaille',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('annee_scolaire_id', sa.Integer(), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('libelle', sa.String(length=100), nullable=True),
        sa.ForeignKeyConstraint(['annee_scolaire_id'], ['annee_scolaire.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('annee_scolaire_id', 'date', name='uq_jour_non_travaille'),
    )
    op.create_table(
        'bilan_trimestre',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('etablissement_id', sa.Integer(), nullable=False),
        sa.Column('trimestre_id', sa.Integer(), nullable=False),
        sa.Column('commentaire_style', sa.String(length=10), nullable=False, server_default='courant'),
        sa.Column('commentaire_formule', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('commentaire_texte', sa.Text(), nullable=True),
        sa.Column('analyse_textes', sa.Text(), nullable=True),
        sa.Column('heures_corrigees', sa.Text(), nullable=True),
        sa.Column('avis_intro', sa.Text(), nullable=True),
        sa.Column('avis_raisons', sa.Text(), nullable=True),
        sa.Column('avis_mesures', sa.Text(), nullable=True),
        sa.Column('modifie_le', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['etablissement_id'], ['etablissement.id']),
        sa.ForeignKeyConstraint(['trimestre_id'], ['trimestre.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('trimestre_id', name='uq_bilan_trimestre'),
    )


def downgrade():
    op.drop_table('bilan_trimestre')
    op.drop_table('jour_non_travaille')
    op.drop_table('sanction_conseil')
    op.drop_index('ix_absence_enseignant_enseignant', table_name='absence_enseignant')
    op.drop_index('ix_absence_enseignant_etab_annee', table_name='absence_enseignant')
    op.drop_table('absence_enseignant')
    op.drop_table('progression_sequence')
    op.drop_table('progression_prevue')
    with op.batch_alter_table('matiere') as batch:
        batch.drop_column('type_enseignement')
    with op.batch_alter_table('classe') as batch:
        batch.drop_constraint('fk_classe_filiere', type_='foreignkey')
        batch.drop_column('filiere_id')
    op.drop_table('filiere')
