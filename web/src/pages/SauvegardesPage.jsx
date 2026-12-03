import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { API_BASE, api } from '../lib/api';
import { fmtHorodatage } from '../components/Historique';
import RestaurationEtablissementModal from '../components/RestaurationEtablissementModal';
import { PageHeader, StatCard, TBody, TableCard, useToast } from '../components/ui';

// Sauvegardes de la plateforme (cf. /api/superadmin/sauvegardes).
// Produites chaque nuit par le conteneur « backup » (infra/backup/), avec
// copie chiffrée sur Google Drive. Réservé au SuperAdmin : une sauvegarde
// contient les données de TOUS les établissements.
//
// Chaque sauvegarde est aussi découpée par établissement : le sélecteur
// « Établissement » affiche, pour l'un d'eux, ses seules données à
// télécharger, et permet de le restaurer sans toucher aux autres.

const TYPES = {
  auto: { label: 'Automatique', badge: 'bg-label-primary' },
  manuelle: { label: 'Manuelle', badge: 'bg-label-info' },
  'avant-restauration': { label: 'Avant restauration', badge: 'bg-label-warning' },
};

function fmtTaille(octets) {
  if (octets === null || octets === undefined) return '—';
  if (octets < 1024) return `${octets} o`;
  const unites = ['Ko', 'Mo', 'Go'];
  let v = octets / 1024;
  let i = 0;
  while (v >= 1024 && i < unites.length - 1) { v /= 1024; i += 1; }
  return `${v.toLocaleString('fr-FR', { maximumFractionDigits: v < 10 ? 1 : 0 })} ${unites[i]}`;
}

function StatutBadge({ statut }) {
  const s = {
    ok: ['bg-label-success', 'OK'],
    echec: ['bg-label-danger', 'Échec'],
    en_cours: ['bg-label-info', 'En cours'],
    non_configure: ['bg-label-warning', 'Non configurée'],
  }[statut] || ['bg-label-secondary', '—'];
  return <span className={`badge ${s[0]}`}>{s[1]}</span>;
}

export default function SauvegardesPage() {
  const toast = useToast();
  const [donnees, setDonnees] = useState(null);
  const [erreur, setErreur] = useState('');
  const [demande, setDemande] = useState(false);
  const [telechargement, setTelechargement] = useState(null);
  const [etabId, setEtabId] = useState('');
  const [restauration, setRestauration] = useState(null); // { sauvegarde, etab }
  const minuteur = useRef(null);
  const [ouvertureLe] = useState(() => Date.now());

  const charger = useCallback(async () => {
    try {
      setDonnees(await api.get('/superadmin/sauvegardes', { sansCopieLocale: true }));
      setErreur('');
    } catch (e) {
      setErreur(e.message);
      setDonnees((d) => d || { sauvegardes: [], alertes: [] });
    }
  }, []);

  useEffect(() => { charger(); }, [charger]);

  // Sauvegarde ou restauration demandée / en cours : on rafraîchit jusqu'à la fin.
  const restaurationActive = donnees?.restauration_en_attente || donnees?.etat?.restauration_statut === 'en_cours';
  const actif = donnees?.en_cours || donnees?.demande_en_attente || restaurationActive;
  useEffect(() => {
    if (!actif) return undefined;
    minuteur.current = setInterval(charger, 5000);
    return () => clearInterval(minuteur.current);
  }, [actif, charger]);

  const sauvegarderMaintenant = async () => {
    setDemande(true);
    try {
      const r = await api.post('/superadmin/sauvegardes');
      toast(r.message);
      await charger();
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setDemande(false);
    }
  };

  // Lien direct (le navigateur gère le téléchargement et sa progression,
  // sans charger le fichier en mémoire). Le GET préalable renouvelle la
  // session si le jeton d'accès a expiré (cookies httpOnly).
  // `chemin` : « base » / « fichiers », ou « etablissements/<id>/base »…
  const telecharger = async (s, chemin) => {
    setTelechargement(`${s.id}/${chemin}`);
    try {
      await api.get('/superadmin/sauvegardes', { sansCopieLocale: true });
      const lien = document.createElement('a');
      lien.href = `${API_BASE}/superadmin/sauvegardes/${encodeURIComponent(s.id)}/${chemin}`;
      lien.rel = 'noopener';
      document.body.appendChild(lien);
      lien.click();
      lien.remove();
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setTimeout(() => setTelechargement(null), 1500);
    }
  };

  const etat = donnees?.etat;
  const sauvegardes = donnees?.sauvegardes || [];
  const derniere = sauvegardes[0];
  const conservation = etat?.conservation || { jours: 7, semaines: 4, mois: 6 };
  const chargement = donnees === null;

  // Établissements proposés : ceux d'aujourd'hui, plus ceux qui ne figurent
  // plus que dans des sauvegardes (supprimés depuis), avec leur dernier nom.
  const etablissements = useMemo(() => {
    const liste = new Map((donnees?.etablissements || []).map((e) => [e.id, { ...e, supprime: false }]));
    (donnees?.sauvegardes || []).forEach((s) => (s.etablissements || []).forEach((e) => {
      if (!liste.has(e.id)) liste.set(e.id, { id: e.id, nom: e.nom, code: e.code, supprime: true });
    }));
    return [...liste.values()].sort((a, b) => (a.nom || '').localeCompare(b.nom || '', 'fr'));
  }, [donnees]);
  const etab = etablissements.find((e) => String(e.id) === etabId);
  const lignesEtab = etab ? sauvegardes.map((s) => ({ s, e: (s.etablissements || []).find((x) => x.id === etab.id) })) : [];
  const nomEtab = (id) => etablissements.find((e) => String(e.id) === String(id))?.nom || `établissement n° ${id}`;

  // Dernière restauration : affichée pendant 7 jours.
  const derniereRestau = etat?.restauration_statut && etat?.restauration_date
    && ouvertureLe - new Date(etat.restauration_date).getTime() < 7 * 24 * 3600 * 1000 ? etat : null;

  return (
    <>
      <PageHeader title="Sauvegardes" subtitle="Copies de la base de données et des fichiers de toute la plateforme">
        <button type="button" className="btn btn-primary btn-sm" onClick={sauvegarderMaintenant} disabled={demande || actif}>
          {demande || actif ? <span className="spinner-border spinner-border-sm me-1" /> : <i className="bx bx-save me-1" />}
          {actif ? 'Sauvegarde en cours…' : 'Sauvegarder maintenant'}
        </button>
      </PageHeader>

      {(donnees?.alertes || []).map((a) => (
        <div key={a.message} className={`alert alert-${a.niveau} d-flex gap-2 small`}>
          <i className={`bx ${a.niveau === 'danger' ? 'bx-error-circle' : 'bx-error'} mt-1`} />
          <div>{a.message}</div>
        </div>
      ))}

      {restaurationActive ? (
        <div className="alert alert-info d-flex gap-2 small">
          <span className="spinner-border spinner-border-sm mt-1" />
          <div>
            Restauration en cours{etat?.restauration_statut === 'en_cours' && etat?.restauration_etablissement
              ? <> de <strong>{nomEtab(etat.restauration_etablissement)}</strong></> : null} : sauvegarde de sécurité,
            puis remplacement des données. Cela peut prendre quelques minutes.
          </div>
        </div>
      ) : derniereRestau && (
        <div className={`alert alert-${derniereRestau.restauration_statut === 'ok' ? 'success' : 'danger'} d-flex gap-2 small`}>
          <i className={`bx ${derniereRestau.restauration_statut === 'ok' ? 'bx-check-circle' : 'bx-error-circle'} mt-1`} />
          <div>
            <strong>Dernière restauration ({fmtHorodatage(derniereRestau.restauration_date)}) :</strong>{' '}
            {derniereRestau.restauration_message || (derniereRestau.restauration_statut === 'ok' ? 'terminée.' : 'échec.')}
          </div>
        </div>
      )}

      <div className="row g-3 mb-3">
        <StatCard
          label="Dernière sauvegarde" icon="bx-time-five" loading={chargement}
          color={etat?.dernier_statut === 'echec' ? 'danger' : 'success'}
          value={<span className="fs-5">{derniere ? fmtHorodatage(derniere.date) : '—'}</span>}
          sub={derniere ? `${fmtTaille(derniere.base_octets)} de base · ${fmtTaille(derniere.fichiers_octets)} de fichiers` : 'Aucune'}
        />
        <StatCard
          label="Copie Google Drive" icon="bx-cloud-upload" loading={chargement}
          color={etat?.drive_statut === 'ok' ? 'success' : 'warning'}
          value={<StatutBadge statut={etat?.drive_statut} />}
          sub={etat?.drive_dernier_envoi ? `Dernier envoi : ${fmtHorodatage(etat.drive_dernier_envoi)}` : 'Aucun envoi'}
        />
        <StatCard
          label="Test de restauration" icon="bx-check-shield" loading={chargement}
          color={etat?.verif_statut === 'echec' ? 'danger' : 'info'}
          value={<StatutBadge statut={etat?.verif_statut} />}
          sub={etat?.verif_date ? `${fmtHorodatage(etat.verif_date)} · chaque dimanche` : 'Chaque dimanche'}
        />
        <StatCard
          label="Planification" icon="bx-calendar" color="primary" loading={chargement}
          value={<span className="fs-5">Chaque nuit à {etat?.heure_planifiee || '02:30'}</span>}
          sub={`Conservées : ${conservation.jours} jours, ${conservation.semaines} semaines, ${conservation.mois} mois`}
        />
      </div>

      <div className="card mb-3">
        <div className="card-body d-flex flex-wrap align-items-center gap-3 py-3">
          <label className="fw-semibold mb-0" htmlFor="sauvegardes-etab"><i className="bx bx-buildings me-1" />Établissement</label>
          <select
            id="sauvegardes-etab" className="form-select form-select-sm w-auto" style={{ minWidth: '16rem' }}
            value={etabId} onChange={(e) => setEtabId(e.target.value)}
          >
            <option value="">Toute la plateforme</option>
            {etablissements.map((e) => (
              <option key={e.id} value={String(e.id)}>{e.nom}{e.code ? ` (${e.code})` : ''}{e.supprime ? ' (supprimé)' : ''}</option>
            ))}
          </select>
          <small className="text-muted">
            {etab
              ? 'Données de cet établissement seulement : téléchargement et restauration sans toucher aux autres.'
              : 'Choisissez un établissement pour télécharger ou restaurer ses seules données.'}
          </small>
        </div>
      </div>

      <div className="alert alert-warning d-flex gap-2 small">
        <i className="bx bx-shield-quarter mt-1" />
        <div>
          {etab
            ? <>Ces fichiers contiennent les données personnelles de <strong>{etab.nom}</strong> (élèves, notes, paiements, photos).</>
            : <>Une sauvegarde contient les données de <strong>tous les établissements</strong> (élèves, notes, paiements, photos).</>}
          {' '}Ne la conservez que sur un support protégé et ne la transmettez jamais par messagerie.
        </div>
      </div>

      {etab ? (
        <TableCard title={`Sauvegardes de ${etab.nom}`} icon="bx-archive" count={lignesEtab.filter((l) => l.e).length}>
          <table className="table table-hover align-middle mb-0">
            <thead>
              <tr><th>Date</th><th>Type</th><th>Base de données</th><th>Fichiers</th><th className="text-end">Actions</th></tr>
            </thead>
            <TBody colSpan={5} loading={chargement} error={erreur} rows={lignesEtab.length} empty="Aucune sauvegarde pour le moment.">
              {lignesEtab.map(({ s, e }) => {
                const type = TYPES[s.type] || { label: s.type, badge: 'bg-label-secondary' };
                const prefixe = e ? `etablissements/${e.id}` : '';
                return (
                  <tr key={s.id} className={e ? '' : 'text-muted'}>
                    <td className="fw-semibold">{fmtHorodatage(s.date)}</td>
                    <td><span className={`badge ${type.badge}`}>{type.label}</span></td>
                    {e ? (
                      <>
                        <td className="small">
                          {fmtTaille(e.base_octets)}
                          {e.eleves !== null && e.eleves !== undefined ? <span className="text-muted"> · {e.eleves} élève{e.eleves > 1 ? 's' : ''}</span> : null}
                          {e.nom && e.nom !== etab.nom ? <div className="text-muted">alors nommé « {e.nom} »</div> : null}
                        </td>
                        <td className="small">{fmtTaille(e.fichiers_octets)}</td>
                        <td className="text-end text-nowrap">
                          <button
                            type="button" className="btn btn-outline-primary btn-sm me-1"
                            onClick={() => telecharger(s, `${prefixe}/base`)} disabled={telechargement === `${s.id}/${prefixe}/base`}
                            title="Schéma et données de cet établissement (.sql.gz)"
                          >
                            <i className="bx bx-data me-1" />Base
                          </button>
                          <button
                            type="button" className="btn btn-outline-secondary btn-sm me-1"
                            onClick={() => telecharger(s, `${prefixe}/fichiers`)}
                            disabled={!e.fichiers_octets || telechargement === `${s.id}/${prefixe}/fichiers`}
                            title="Photos, épreuves et logo de cet établissement (.tar.gz)"
                          >
                            <i className="bx bx-folder me-1" />Fichiers
                          </button>
                          <button
                            type="button" className="btn btn-outline-danger btn-sm"
                            onClick={() => setRestauration({ sauvegarde: s, etab: e })} disabled={actif}
                            title={actif ? 'Une sauvegarde ou une restauration est en cours' : 'Remplacer les données actuelles de cet établissement par celles-ci'}
                          >
                            <i className="bx bx-history me-1" />Restaurer
                          </button>
                        </td>
                      </>
                    ) : (
                      <td colSpan={3} className="small">
                        {s.decoupe && s.decoupe !== 'ok'
                          ? <span className="text-danger">Découpage par établissement en échec : {s.decoupe.replace(/^echec : /, '')}</span>
                          : (s.etablissements || []).length
                            ? "L'établissement n'existait pas encore à cette date."
                            : 'Sauvegarde non découpée par établissement (antérieure à cette fonction).'}
                      </td>
                    )}
                  </tr>
                );
              })}
            </TBody>
          </table>
        </TableCard>
      ) : (
        <TableCard title="Sauvegardes disponibles" icon="bx-archive" count={donnees ? sauvegardes.length : undefined}>
          <table className="table table-hover align-middle mb-0">
            <thead>
              <tr><th>Date</th><th>Type</th><th>Base de données</th><th>Fichiers</th><th>Établissements</th><th className="text-end">Télécharger</th></tr>
            </thead>
            <TBody colSpan={6} loading={chargement} error={erreur} rows={sauvegardes.length} empty="Aucune sauvegarde pour le moment.">
              {sauvegardes.map((s) => {
                const type = TYPES[s.type] || { label: s.type, badge: 'bg-label-secondary' };
                return (
                  <tr key={s.id}>
                    <td className="fw-semibold">{fmtHorodatage(s.date)}</td>
                    <td><span className={`badge ${type.badge}`}>{type.label}</span></td>
                    <td className="small">{fmtTaille(s.base_octets)}{s.tables ? <span className="text-muted"> · {s.tables} tables</span> : null}</td>
                    <td className="small">{fmtTaille(s.fichiers_octets)}</td>
                    <td className="small">
                      {s.decoupe && s.decoupe !== 'ok'
                        ? <span className="badge bg-label-danger" title={s.decoupe}>Découpage en échec</span>
                        : (s.etablissements || []).length || <span className="text-muted">—</span>}
                    </td>
                    <td className="text-end text-nowrap">
                      <button
                        type="button" className="btn btn-outline-primary btn-sm me-1"
                        onClick={() => telecharger(s, 'base')} disabled={!s.base_octets || telechargement === `${s.id}/base`}
                        title="Dump SQL compressé (.sql.gz)"
                      >
                        <i className="bx bx-data me-1" />Base
                      </button>
                      <button
                        type="button" className="btn btn-outline-secondary btn-sm"
                        onClick={() => telecharger(s, 'fichiers')} disabled={!s.fichiers_octets || telechargement === `${s.id}/fichiers`}
                        title="Logos, photos, bulletins et épreuves (.tar.gz)"
                      >
                        <i className="bx bx-folder me-1" />Fichiers
                      </button>
                    </td>
                  </tr>
                );
              })}
            </TBody>
          </table>
        </TableCard>
      )}

      {restauration && (
        <RestaurationEtablissementModal
          sauvegarde={restauration.sauvegarde}
          etab={restauration.etab}
          onClose={() => setRestauration(null)}
          onDemandee={() => { setRestauration(null); charger(); }}
        />
      )}
    </>
  );
}
