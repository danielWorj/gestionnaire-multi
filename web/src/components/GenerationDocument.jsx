import { useEffect, useRef, useState } from 'react';
import { api } from '../lib/api';
import { telechargerBlob } from '../lib/bilan';
import Modal from './Modal';

// Fenêtre de progression affichée pendant la génération d'un document Word.
// Le serveur répond en une seule fois : l'avancement est ESTIMÉ d'après la
// durée de la dernière génération du même document sur cet appareil, et
// n'atteint 100 % qu'une fois le fichier reçu.
//
//   const { generer, enCours, fenetre } = useGenerationDocument();
//   generer({ type: 'bilan', chemin: '/bilan/docx?…', nom: 'bilan.docx' });

const DOCUMENTS = {
  bilan: {
    titre: 'Génération du bilan pédagogique',
    etapes: ['Calcul des évaluations', 'Synthèse du suivi pédagogique', 'Analyse et avis', 'Mise en page du document Word'],
    duree: 15000,
  },
  fiches: {
    titre: 'Génération des fiches de suivi',
    etapes: ['Lecture des fiches', 'Calcul de la réussite des élèves', 'Tableaux par matière', 'Mise en page du document Word'],
    duree: 15000,
  },
  fiche: {
    titre: 'Génération de la fiche de suivi',
    etapes: ['Lecture de la fiche', 'Calcul de la réussite des élèves', 'Mise en page du document Word'],
    duree: 4000,
  },
};

const cleDuree = (type) => `duree_document_${type}`;

function dureeEstimee(type) {
  try {
    const ms = Number(localStorage.getItem(cleDuree(type)));
    if (ms > 0) return Math.min(Math.max(ms, 1000), 120000);
  } catch { /* stockage indisponible */ }
  return DOCUMENTS[type].duree;
}

export function useGenerationDocument() {
  const [demande, setDemande] = useState(null);
  const [etat, setEtat] = useState(null); // 'encours' | 'pret' | 'erreur'
  const [erreur, setErreur] = useState('');
  const [avancement, setAvancement] = useState(0);
  const controleur = useRef(null);

  // Quitter la page annule la génération en cours.
  useEffect(() => () => controleur.current?.abort(), []);

  useEffect(() => {
    if (etat !== 'encours') return undefined;
    const debut = Date.now();
    const duree = dureeEstimee(demande.type);
    const minuterie = setInterval(() => {
      // Ralentit en approchant de 95 % si le serveur met plus de temps que prévu.
      setAvancement(95 * (1 - Math.exp((-2 * (Date.now() - debut)) / duree)));
    }, 200);
    return () => clearInterval(minuterie);
  }, [etat, demande]);

  useEffect(() => {
    if (etat !== 'pret') return undefined;
    const minuterie = setTimeout(() => setEtat(null), 1200);
    return () => clearTimeout(minuterie);
  }, [etat]);

  const generer = async (nouvelle) => {
    controleur.current?.abort();
    const c = new AbortController();
    controleur.current = c;
    setDemande(nouvelle);
    setErreur('');
    setAvancement(0);
    setEtat('encours');
    const debut = Date.now();
    try {
      const blob = await api.blob(nouvelle.chemin, { signal: c.signal });
      if (c.signal.aborted) return;
      try { localStorage.setItem(cleDuree(nouvelle.type), String(Date.now() - debut)); } catch { /* stockage indisponible */ }
      telechargerBlob(blob, nouvelle.nom);
      setAvancement(100);
      setEtat('pret');
    } catch (e) {
      if (c.signal.aborted) return;
      setErreur(e.message);
      setEtat('erreur');
    }
  };

  const fermer = () => {
    controleur.current?.abort();
    setEtat(null);
  };

  let fenetre = null;
  if (etat) {
    const { titre, etapes } = DOCUMENTS[demande.type];
    const courante = etat === 'pret' ? etapes.length : Math.min(etapes.length - 1, Math.floor((avancement / 95) * etapes.length));
    const pourcent = Math.round(avancement);
    fenetre = (
      <Modal
        title={titre}
        subtitle={demande.detail}
        size=""
        onClose={fermer}
        footer={etat === 'pret' ? null : (
          <>
            <button type="button" className="btn btn-outline-secondary" onClick={fermer}>{etat === 'erreur' ? 'Fermer' : 'Annuler'}</button>
            {etat === 'erreur' && <button type="button" className="btn btn-primary" onClick={() => generer(demande)}>Réessayer</button>}
          </>
        )}
      >
        {etat === 'erreur' ? (
          <div className="alert alert-danger mb-0" role="alert"><i className="bx bx-error-circle me-1" />{erreur}</div>
        ) : (
          <>
            <div className="d-flex justify-content-between small mb-1">
              <span role="status">{etat === 'pret' ? 'Document prêt, téléchargement lancé' : `${etapes[courante]}…`}</span>
              <b>{pourcent} %</b>
            </div>
            <div className="progress mb-3" style={{ height: 10 }} role="progressbar" aria-label={titre} aria-valuenow={pourcent} aria-valuemin={0} aria-valuemax={100}>
              <div className={`progress-bar ${etat === 'pret' ? 'bg-success' : 'progress-bar-striped progress-bar-animated'}`} style={{ width: `${avancement}%` }} />
            </div>
            <ul className="list-unstyled small mb-0">
              {etapes.map((e, i) => (
                <li key={e} className={`d-flex align-items-center gap-2 py-1 ${i > courante ? 'text-muted' : ''}`}>
                  {i < courante ? <i className="bx bx-check-circle text-success fs-5" />
                    : i === courante ? <span className="spinner-border spinner-border-sm text-primary mx-1" />
                      : <i className="bx bx-circle fs-5" />}
                  {e}
                </li>
              ))}
            </ul>
          </>
        )}
      </Modal>
    );
  }
  return { generer, enCours: etat === 'encours', fenetre };
}
