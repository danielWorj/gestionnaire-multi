import { useEffect, useState } from 'react';

// Outils partagés des écrans du bilan pédagogique (bilan, fiches de suivi,
// absences des enseignants, sanctions du conseil).

// 12.5 -> « 12,50 » ; null -> « — ».
export function fr(valeur, decimales = 2) {
  if (valeur === null || valeur === undefined || Number.isNaN(valeur)) return '—';
  return Number(valeur).toFixed(decimales).replace('.', ',');
}

// Heures : entier si rond, une décimale sinon.
export function heures(valeur) {
  if (valeur === null || valeur === undefined) return '—';
  return Math.abs(valeur - Math.round(valeur)) < 0.05 ? String(Math.round(valeur)) : fr(valeur, 1);
}

// État d'un taux (cf. server/services/bilan_services._etat) -> classes de couleur.
export const TEXTE_ETAT = { ok: 'text-success', retard: 'text-warning', retard_important: 'text-danger' };
export const FOND_ETAT = { ok: 'var(--bs-success, #71dd37)', retard: 'var(--bs-warning, #ffab00)', retard_important: 'var(--bs-danger, #ff3e1d)' };
export const BADGE_ETAT = {
  ok: ['bg-label-success', 'Dans les temps'],
  retard: ['bg-label-warning', 'Léger retard'],
  retard_important: ['bg-label-danger', 'Retard important'],
};

export function etatReussite(taux) {
  if (taux === null || taux === undefined) return null;
  return taux >= 50 ? 'ok' : taux >= 35 ? 'retard' : 'retard_important';
}

// Téléphone (< 768 px) : les grilles deviennent des fiches.
const REQUETE_MOBILE = '(max-width: 767.98px)';

export function useEstMobile() {
  const [mobile, setMobile] = useState(() => typeof window !== 'undefined' && window.matchMedia(REQUETE_MOBILE).matches);
  useEffect(() => {
    const mq = window.matchMedia(REQUETE_MOBILE);
    const maj = () => setMobile(mq.matches);
    mq.addEventListener?.('change', maj);
    return () => mq.removeEventListener?.('change', maj);
  }, []);
  return mobile;
}

export function telechargerBlob(blob, nom) {
  const url = URL.createObjectURL(blob);
  const lien = document.createElement('a');
  lien.href = url;
  lien.download = nom;
  document.body.appendChild(lien);
  lien.click();
  lien.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const SANCTIONS = [
  { value: '', label: 'Aucune' },
  { value: 'avertissement', label: 'Avertissement' },
  { value: 'blame', label: 'Blâme' },
];

// ── Fiches de suivi ─────────────────────────────────────────────────────

export function etatFiche(f) {
  if (f.etat === 'complete') return ['bg-label-success', 'Complète', 'bx-check'];
  if (f.etat === 'partielle') {
    return ['bg-label-warning', `${f.a_remplir} niveau${f.a_remplir > 1 ? 'x' : ''} à remplir`, null];
  }
  return ['bg-label-secondary', 'Pas commencée', null];
}

export function nomFiliere(filiere, avecFilieres) {
  if (filiere) return filiere.code;
  return avecFilieres ? 'Sans filière' : 'Toutes les classes';
}

export function lienFiche(matiereId, filiereId, trimestreId) {
  return `/fiches-suivi/${matiereId}/${filiereId || 0}?trimestre=${trimestreId}`;
}
