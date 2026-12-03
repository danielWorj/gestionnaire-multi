import { useState } from 'react';
import Modal from './Modal';
import { api } from '../lib/api';
import { fmtHorodatage } from './Historique';
import { useToast } from './ui';

// Restauration d'UN établissement depuis une sauvegarde (SuperAdmin).
// Exécutée par le conteneur « backup » : sauvegarde de sécurité complète,
// puis remplacement des seules données de cet établissement, en une
// transaction (cf. infra/backup/sauvegarde.sh, restaurer_etablissement).
// Confirmation : retaper le nom de l'établissement.

const normaliser = (t) => (t || '').split(/\s+/).filter(Boolean).join(' ').toLocaleLowerCase('fr');

export default function RestaurationEtablissementModal({ sauvegarde, etab, onClose, onDemandee }) {
  const toast = useToast();
  const [confirmation, setConfirmation] = useState('');
  const [fichiers, setFichiers] = useState(Boolean(etab.fichiers_octets));
  const [envoi, setEnvoi] = useState(false);
  const valide = normaliser(confirmation) === normaliser(etab.nom);

  const restaurer = async () => {
    if (!valide || envoi) return;
    setEnvoi(true);
    try {
      const r = await api.post(
        `/superadmin/sauvegardes/${encodeURIComponent(sauvegarde.id)}/etablissements/${etab.id}/restaurer`,
        { confirmation, fichiers },
      );
      toast(r.message);
      onDemandee();
    } catch (e) {
      toast(e.message, 'error');
      setEnvoi(false);
    }
  };

  return (
    <Modal
      size=""
      headerClassName="border-danger-subtle"
      title={<span className="text-danger"><i className="bx bx-history me-2" />Restaurer un établissement</span>}
      subtitle={`${etab.nom} · sauvegarde du ${fmtHorodatage(sauvegarde.date)}`}
      onClose={onClose}
      onSubmit={restaurer}
      footer={(
        <>
          <button type="button" className="btn btn-outline-secondary" onClick={onClose}>Annuler</button>
          <button type="submit" className="btn btn-danger" disabled={!valide || envoi}>
            {envoi ? <span className="spinner-border spinner-border-sm me-1" /> : <i className="bx bx-history me-1" />}
            Restaurer
          </button>
        </>
      )}
    >
      <div className="alert alert-danger d-flex gap-2 small">
        <i className="bx bx-error-circle mt-1" />
        <div>
          Toutes les données actuelles de <strong>{etab.nom}</strong> (élèves, notes, paiements, comptes, configuration…)
          seront <strong>remplacées</strong> par celles du {fmtHorodatage(sauvegarde.date)}. Ce qui a été saisi depuis
          dans cet établissement sera perdu.
        </div>
      </div>
      <ul className="small text-muted ps-3 mb-3">
        <li>Les autres établissements ne sont pas touchés.</li>
        <li>Une sauvegarde de sécurité de toute la plateforme est faite juste avant : l'état actuel reste récupérable.</li>
        <li>Les utilisateurs de l'établissement devront se reconnecter.</li>
        <li>Le journal d'audit est conservé tel quel.</li>
      </ul>

      <div className="form-check mb-3">
        <input
          id="restau-fichiers" type="checkbox" className="form-check-input"
          checked={fichiers} disabled={!etab.fichiers_octets} onChange={(e) => setFichiers(e.target.checked)}
        />
        <label className="form-check-label" htmlFor="restau-fichiers">
          Restaurer aussi les fichiers (photos, épreuves, logo)
          {!etab.fichiers_octets && <span className="text-muted"> : aucun fichier dans cette sauvegarde</span>}
        </label>
      </div>

      <label className="form-label" htmlFor="restau-confirmation">
        Pour confirmer, tapez le nom de l'établissement : <strong className="user-select-all">{etab.nom}</strong>
      </label>
      <input
        id="restau-confirmation" className="form-control" autoComplete="off" autoFocus
        value={confirmation} onChange={(e) => setConfirmation(e.target.value)}
      />
    </Modal>
  );
}
