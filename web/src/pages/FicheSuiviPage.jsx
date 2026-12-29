import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { api } from '../lib/api';
import { useAuth } from '../context/AuthContext';
import { useConfirm, useToast } from '../components/ui';
import GrilleDefilante from '../components/GrilleDefilante';
import { SkelListe } from '../components/Skeleton';
import {
  FOND_ETAT, etatReussite, fr, heures, lienFiche, nomFiliere, telechargerBlob, useEstMobile,
} from '../lib/bilan';
import './bilan.css';

// Une fiche de suivi pédagogique (Annexe n°01), cf.
// server/services/fiche_suivi_services.py. Mêmes colonnes et même ordre que
// le document papier ; une ligne par niveau de la filière.
// Chaque case : saisie (trait plein), valeur proposée (pointillés : emploi
// du temps, absences, professeurs du niveau, trimestre précédent) ou à
// remplir (jaune). Enregistrement à la sortie de la case ; vider une case
// (ou ✕) la ramène à la valeur proposée. Réussite et pourcentages : calculés.

const PAIRES = [
  ['lecons', 'lecons_prevues', 'lecons_faites', 'Nombre de leçons'],
  ['lecons_digitalisees', 'lecons_dig_prevues', 'lecons_dig_faites', 'Leçons digitalisées'],
  ['tp', 'tp_prevus', 'tp_faits', 'Nombre de TP'],
  ['tp_digitalises', 'tp_dig_prevus', 'tp_dig_faits', 'TP digitalisés'],
];
const CHAMPS_TP = ['tp_prevus', 'tp_faits', 'tp_dig_prevus', 'tp_dig_faits'];
const HEURES = ['heures_dues', 'heures_faites'];
const LIBELLES = {
  heures_dues: 'Heures dues', heures_faites: 'Heures faites',
  lecons_prevues: 'Leçons prévues', lecons_faites: 'Leçons faites',
  lecons_dig_prevues: 'Leçons digitalisées prévues', lecons_dig_faites: 'Leçons digitalisées faites',
  tp_prevus: 'TP prévus', tp_faits: 'TP faits', tp_dig_prevus: 'TP digitalisés prévus', tp_dig_faits: 'TP digitalisés faits',
  effectif: 'Effectif des enseignants', en_poste: 'Effectif en poste',
};
const AIDE_PROPOSE = {
  heures_dues: "d'après l'emploi du temps (heures par semaine × semaines de l'année)",
  heures_faites: 'heures écoulées à la fin du trimestre, moins les absences signalées',
  effectif: 'professeurs de la matière sur ce niveau',
  en_poste: "égal à l'effectif",
};

const n0 = (v) => (v === null || v === undefined ? '—' : String(v));
const heure = () => new Date().toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });

// La réponse d'une saisie ne recalcule pas la réussite (notes) : on garde celle déjà chargée.
function fusionner(ancienne, nouvelle) {
  if (!ancienne || nouvelle.avec_resultats) return nouvelle;
  const parCle = Object.fromEntries(ancienne.lignes.map((l) => [l.cle, l]));
  const garder = (n, a) => (a ? { ...n, composes: a.composes, reussis: a.reussis, taux: { ...n.taux, reussite: a.taux.reussite } } : n);
  return {
    ...nouvelle,
    avec_resultats: ancienne.avec_resultats,
    lignes: nouvelle.lignes.map((l) => garder(l, parCle[l.cle])),
    total: garder(nouvelle.total, ancienne.total),
  };
}

function texte(v) {
  return v === null || v === undefined ? '' : String(v).replace('.', ',');
}

// Une case saisissable.
function Case({ ligne, champ, fiche, onCommit, enCours, erreur }) {
  const saisie = ligne.saisies[champ];
  const propose = ligne.proposes[champ];
  const aRemplir = ligne.a_remplir.includes(champ);
  const affiche = saisie ?? (aRemplir ? null : propose);
  const [v, setV] = useState(texte(affiche));
  // Valeur refusée par le serveur (erreur change à chaque refus) : on revient à la valeur enregistrée.
  useEffect(() => { setV(texte(affiche)); }, [affiche, erreur]);

  if (fiche.sans_tp && CHAMPS_TP.includes(champ)) return <span className="text-muted">—</span>;
  const corrige = saisie !== null && saisie !== undefined && propose !== null && propose !== undefined && saisie !== propose;
  const classe = erreur ? 'erreur' : aRemplir ? 'vide' : (saisie === null || saisie === undefined) && propose !== null && propose !== undefined ? 'pre' : corrige ? 'mod' : '';
  const precedent = aRemplir && propose !== null && propose !== undefined;
  const titre = [
    `${LIBELLES[champ]} — ${ligne.libelle}`,
    corrige ? `Corrigé (valeur proposée : ${texte(propose)})` : '',
    classe === 'pre' && AIDE_PROPOSE[champ] ? `Proposé : ${AIDE_PROPOSE[champ]}` : '',
    classe === 'pre' && !AIDE_PROPOSE[champ] ? 'Repris du trimestre précédent' : '',
    precedent ? `Trimestre précédent : ${texte(propose)} — à mettre à jour` : '',
  ].filter(Boolean).join('\n');

  const valider = () => {
    const brut = v.trim();
    if (brut === texte(affiche)) return;
    onCommit(ligne, champ, brut === '' ? null : brut);
  };
  return (
    <span className="fs-case-wrap">
      <input
        type="text" inputMode={HEURES.includes(champ) ? 'decimal' : 'numeric'} autoComplete="off"
        className={`fs-case ${classe}${enCours ? ' encours' : ''}`} value={v} aria-label={`${LIBELLES[champ]}, ${ligne.libelle}`}
        title={titre} placeholder={aRemplir ? (precedent ? texte(propose) : '?') : ''}
        data-fs-case
        onChange={(e) => setV(e.target.value.replace(/[^0-9.,]/g, ''))}
        onFocus={(e) => e.target.select()}
        onBlur={valider}
        onKeyDown={(e) => {
          if (e.key === 'Enter') {
            e.preventDefault();
            const cases = [...document.querySelectorAll('[data-fs-case]')];
            const i = cases.indexOf(e.target);
            (cases[i + 1] || e.target).focus();
            if (!cases[i + 1]) e.target.blur();
          } else if (e.key === 'Escape') {
            setV(texte(affiche));
          }
        }}
      />
      {corrige && (
        <button type="button" className="raz" title="Revenir à la valeur proposée" aria-label="Revenir à la valeur proposée"
          onMouseDown={(e) => e.preventDefault()} onClick={() => onCommit(ligne, champ, null)}>×</button>
      )}
    </span>
  );
}

function Barre({ libelle, fait, prevu, taux }) {
  const etat = taux === null || taux === undefined ? null : taux >= 50 ? 'ok' : taux >= 30 ? 'retard' : 'retard_important';
  return (
    <div className="bilan-fl">
      <span className="n">{libelle}</span>
      <span className="b">{taux !== null && taux !== undefined && <b style={{ width: `${Math.min(100, taux)}%`, background: FOND_ETAT[etat] || FOND_ETAT.ok }} />}</span>
      <span className="val">{fait ?? '—'}/{prevu ?? '—'}</span>
      <span className="pc">{taux !== null && taux !== undefined ? `${fr(taux, 0)}%` : '—'}</span>
    </div>
  );
}

function Pourcent({ v, decimales = 0 }) {
  return v === null || v === undefined ? '—' : fr(v, decimales);
}

export default function FicheSuiviPage() {
  const toast = useToast();
  const [confirm, confirmNode] = useConfirm();
  const mobile = useEstMobile();
  const navigate = useNavigate();
  const { activeEtablissementId } = useAuth();
  const { matiere, filiere } = useParams();
  const [params] = useSearchParams();
  const trimestre = params.get('trimestre');
  const [fiche, setFiche] = useState(null);
  const [erreur, setErreur] = useState('');
  const [enregistre, setEnregistre] = useState(null);
  const [enCours, setEnCours] = useState(null);
  const [caseErreur, setCaseErreur] = useState(null);
  const [telechargement, setTelechargement] = useState(false);
  const file = useRef(Promise.resolve());
  // Fiche affichée : une réponse arrivée après un changement de fiche est ignorée.
  const ficheAffichee = useRef('');
  ficheAffichee.current = `${matiere}:${Number(filiere) || 0}`;

  const cle = { trimestre_id: Number(trimestre), matiere_id: Number(matiere), filiere_id: Number(filiere) || 0 };
  const requete = `trimestre_id=${trimestre}&matiere_id=${matiere}&filiere_id=${Number(filiere) || 0}`;

  useEffect(() => {
    if (!trimestre) { navigate('/fiches-suivi', { replace: true }); return; }
    setFiche(null);
    setErreur('');
    setEnregistre(null);
    api.get(`/fiches-suivi/fiche?${requete}`, { sansCopieLocale: true })
      .then((f) => { if (f.cle === ficheAffichee.current) setFiche(f); })
      .catch((e) => setErreur(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requete, activeEtablissementId]);

  // Les saisies partent l'une après l'autre (sortie de case rapide au clavier).
  const commit = useCallback((ligne, champ, valeur) => {
    file.current = file.current.then(async () => {
      setEnCours(`${ligne.cle}|${champ}`);
      try {
        const f = await api.put('/fiches-suivi/fiche', { ...cle, niveau_cle: ligne.cle, champ, valeur });
        if (f.cle !== ficheAffichee.current || String(f.trimestre.id) !== String(cle.trimestre_id)) return;
        setFiche((ancienne) => fusionner(ancienne, f));
        setCaseErreur(null);
        setEnregistre(heure());
      } catch (e) {
        setCaseErreur((c) => ({ id: `${ligne.cle}|${champ}`, n: (c?.n || 0) + 1 }));
        toast(e.message, 'error');
      } finally {
        setEnCours(null);
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requete, toast]);

  const basculerTp = async (sansTp) => {
    if (sansTp) {
      const saisis = fiche.lignes.some((l) => CHAMPS_TP.some((k) => l.saisies[k] !== null));
      if (saisis && !(await confirm('Les nombres de TP déjà saisis sur cette fiche seront effacés.', {
        title: 'Pas de TP dans cette matière ?', confirmLabel: 'Oui, pas de TP', confirmIcon: 'bx-check', danger: false, icon: 'bx-wrench',
      }))) return;
    }
    try {
      const f = await api.put('/fiches-suivi/fiche/sans-tp', { ...cle, sans_tp: sansTp });
      setFiche((ancienne) => fusionner(ancienne, f));
      setEnregistre(heure());
    } catch (e) {
      toast(e.message, 'error');
    }
  };

  const telecharger = async () => {
    setTelechargement(true);
    try {
      const blob = await api.blob(`/fiches-suivi/fiche/docx?${requete}`);
      const nom = `fiche_suivi_${fiche.matiere.libelle}_${fiche.filiere?.code || ''}_${fiche.trimestre.libelle}`.replace(/[^\p{L}\p{N}]+/gu, '_');
      telechargerBlob(blob, `${nom}.docx`);
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setTelechargement(false);
    }
  };

  const retour = `/fiches-suivi?trimestre=${trimestre}`;
  if (erreur) {
    return (
      <div className="card"><div className="card-body text-center py-5">
        <i className="bx bx-clipboard fs-1 text-muted d-block mb-2" />
        <div className="text-muted mb-3">{erreur}</div>
        <Link to={retour} className="btn btn-sm btn-outline-primary"><i className="bx bx-arrow-back me-1" />Fiches de suivi</Link>
      </div></div>
    );
  }
  if (!fiche) return <div className="card"><SkelListe lignes={6} label="Chargement de la fiche…" className="px-3 py-2" /></div>;

  const t = fiche.total;
  const filiereNom = fiche.filiere
    ? (fiche.filiere.libelle && fiche.filiere.libelle !== fiche.filiere.code ? `${fiche.filiere.code} · ${fiche.filiere.libelle}` : fiche.filiere.code)
    : nomFiliere(null, fiche.avec_filieres);
  const reste = fiche.nb_niveaux - fiche.complets;
  const props = (l, champ) => ({
    ligne: l, champ, fiche, onCommit: commit,
    enCours: enCours === `${l.cle}|${champ}`, erreur: caseErreur?.id === `${l.cle}|${champ}` ? caseErreur.n : 0,
  });
  const reussite = (x) => (fiche.avec_resultats ? x : null);
  const etatEnreg = enCours ? (
    <span className="fs-etat-enreg"><span className="spinner-border spinner-border-sm" />Enregistrement…</span>
  ) : enregistre ? (
    <span className="fs-etat-enreg ok"><i className="bx bx-check" />Enregistré à {enregistre}</span>
  ) : fiche.modifie_le ? (
    <span className="fs-etat-enreg" title={fiche.modifie_par || ''}>
      <i className="bx bx-time-five" />Modifiée le {new Date(fiche.modifie_le).toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}
    </span>
  ) : <span className="fs-etat-enreg"><i className="bx bx-info-circle" />Enregistrement automatique</span>;

  const caseTp = (
    <div className="form-check mb-0">
      <input className="form-check-input" type="checkbox" id="fs-sans-tp" checked={fiche.sans_tp} onChange={(e) => basculerTp(e.target.checked)} />
      <label className="form-check-label" htmlFor="fs-sans-tp">Pas de TP dans cette matière</label>
    </div>
  );

  const navigation = (
    <div className="fs-nav">
      {fiche.precedente ? (
        <Link className="btn btn-sm btn-outline-secondary" to={lienFiche(fiche.precedente.matiere_id, fiche.precedente.filiere_id, trimestre)}>
          <i className="bx bx-chevron-left" />{fiche.precedente.matiere}{fiche.precedente.filiere ? ` · ${fiche.precedente.filiere}` : ''}
        </Link>
      ) : <span />}
      <span className="small text-muted align-self-center">Fiche {fiche.position} / {fiche.nb_fiches}</span>
      {fiche.suivante ? (
        <Link className="btn btn-sm btn-outline-primary" to={lienFiche(fiche.suivante.matiere_id, fiche.suivante.filiere_id, trimestre)}>
          {fiche.suivante.matiere}{fiche.suivante.filiere ? ` · ${fiche.suivante.filiere}` : ''}<i className="bx bx-chevron-right" />
        </Link>
      ) : <span />}
    </div>
  );

  return (
    <>
      {confirmNode}
      <div className="d-flex align-items-center gap-2 flex-wrap mb-3">
        <Link to={retour} className="btn btn-icon btn-sm btn-text-secondary rounded-pill" title="Retour aux fiches" aria-label="Retour aux fiches">
          <i className="bx bx-arrow-back fs-4" />
        </Link>
        <div className="me-auto" style={{ minWidth: 0 }}>
          <h4 className="mb-0 text-truncate">{mobile ? `${fiche.matiere.libelle} · ${fiche.filiere?.code || filiereNom}` : `Fiche de suivi pédagogique · ${fiche.trimestre.libelle}`}</h4>
          <div className="small text-muted">
            {mobile ? fiche.trimestre.libelle : `Annexe n°01 · ${fiche.annee.libelle}`}
            {' · '}
            {reste ? <span className="text-warning">{reste} niveau{reste > 1 ? 'x' : ''} à remplir</span> : <span className="text-success">Complète</span>}
          </div>
        </div>
        {etatEnreg}
        {!mobile && (
          <button type="button" className="btn btn-sm btn-outline-secondary" disabled={telechargement} onClick={telecharger}>
            {telechargement ? <span className="spinner-border spinner-border-sm me-1" /> : <i className="bx bxs-file-doc me-1" />}Annexe n°01 (Word)
          </button>
        )}
      </div>

      {!mobile && (
        <div className="fs-entete">
          <div><div className="l">Établissement</div><div className="v" title={fiche.etablissement}>{fiche.etablissement}</div></div>
          <div><div className="l">Spécialité / série</div><div className="v" title={filiereNom}>{filiereNom}</div></div>
          <div><div className="l">Module</div><div className="v" title={fiche.matiere.libelle}>{fiche.matiere.libelle}</div></div>
          <div><div className="l">Animateur pédagogique</div><div className="v">{fiche.animateur?.nom || <span className="text-muted fw-normal">Non désigné</span>}</div></div>
        </div>
      )}

      {mobile ? (
        <>
          <div className="d-flex justify-content-between align-items-center mb-2 small">{caseTp}</div>
          {fiche.lignes.map((l) => (
            <div key={l.cle} className={`fs-niv${l.complete ? '' : ' a-remplir'}`}>
              <div className="h">{l.libelle} <small>{l.classes.join(', ')}</small>
                <span className={`badge ${l.complete ? 'bg-label-success' : 'bg-label-warning'}`}>{l.complete ? 'Complète' : 'À remplir'}</span>
              </div>
              <div className="fs-rub">Couverture des heures</div>
              <div className="fs-paire">
                <label>Heures dues<Case {...props(l, 'heures_dues')} /></label>
                <label>Heures faites<Case {...props(l, 'heures_faites')} /></label>
              </div>
              {PAIRES.map(([cle, prevu, fait, libelle]) => (
                fiche.sans_tp && cle.startsWith('tp') ? null : (
                  <div key={cle}>
                    <div className="fs-rub">{libelle}</div>
                    <div className="fs-paire">
                      <label>Prévu<Case {...props(l, prevu)} /></label>
                      <label>Fait<Case {...props(l, fait)} /></label>
                    </div>
                  </div>
                )
              ))}
              {fiche.sans_tp && (
                <>
                  <div className="fs-rub">TP · TP digitalisés</div>
                  <div className="fs-ligne"><span>Pas de TP dans cette matière</span><b>—</b></div>
                </>
              )}
              <div className="fs-rub">Réussite des élèves</div>
              <div className="fs-ligne">
                {fiche.avec_resultats
                  ? <><span>{n0(l.composes)} ont composé · {n0(l.reussis)} ont la moyenne</span><b><Pourcent v={l.taux.reussite} decimales={2} /> %</b></>
                  : <span>Pas encore de notes ce trimestre</span>}
              </div>
              <div className="fs-rub">Assiduité des enseignants</div>
              <div className="fs-paire">
                <label>Effectif<Case {...props(l, 'effectif')} /></label>
                <label>En poste<Case {...props(l, 'en_poste')} /></label>
              </div>
              <div className="fs-ligne"><span>Assiduité</span><b><Pourcent v={l.taux.assiduite} /> %</b></div>
            </div>
          ))}
          <div className="bilan-fiche total">
            <div className="h">Total de la fiche</div>
            <div className="fs-rub">Couverture des heures</div>
            <Barre libelle="Heures" fait={heures(t.valeurs.heures_faites)} prevu={heures(t.valeurs.heures_dues)} taux={t.taux.heures} />
            <div className="fs-rub">Couverture des programmes</div>
            <Barre libelle="Leçons" fait={t.valeurs.lecons_faites} prevu={t.valeurs.lecons_prevues} taux={t.taux.lecons} />
            <div className="fs-ligne"><span>Leçons digitalisées (fait / prévu)</span><b>{n0(t.valeurs.lecons_dig_faites)} / {n0(t.valeurs.lecons_dig_prevues)}</b></div>
            <div className="fs-rub">Réalisation des TP</div>
            {fiche.sans_tp ? <div className="fs-ligne"><span>TP · TP digitalisés</span><b>— · —</b></div> : (
              <>
                <Barre libelle="TP" fait={t.valeurs.tp_faits} prevu={t.valeurs.tp_prevus} taux={t.taux.tp} />
                <div className="fs-ligne"><span>TP digitalisés (fait / prévu)</span><b>{n0(t.valeurs.tp_dig_faits)} / {n0(t.valeurs.tp_dig_prevus)}</b></div>
              </>
            )}
            <div className="fs-rub">Réussite des élèves</div>
            <div className="fs-ligne">
              <span>{n0(reussite(t.composes))} ont composé · {n0(reussite(t.reussis))} ont la moyenne</span>
              <b className={etatReussite(reussite(t.taux.reussite)) === 'ok' ? 'text-success' : ''}><Pourcent v={reussite(t.taux.reussite)} decimales={2} /> %</b>
            </div>
            <div className="fs-rub">Assiduité des enseignants</div>
            <div className="fs-ligne"><span>Effectif {n0(t.valeurs.effectif)} · en poste {n0(t.valeurs.en_poste)}</span><b><Pourcent v={t.taux.assiduite} /> %</b></div>
          </div>
          <button type="button" className="btn btn-outline-secondary w-100" disabled={telechargement} onClick={telecharger}>
            {telechargement ? <span className="spinner-border spinner-border-sm me-1" /> : <i className="bx bxs-file-doc me-1" />}Annexe n°01 (Word)
          </button>
          <div className="small text-muted mt-2">
            Pointillés : valeur proposée (emploi du temps, absences, trimestre précédent). Videz une case pour revenir à la valeur proposée.
          </div>
          {navigation}
        </>
      ) : (
        <div className="card">
          <div className="card-body p-3">
            <GrilleDefilante>
              <table className="bilan-grille fs-grille">
                <thead>
                  <tr>
                    <th className="col1" rowSpan={3}>Classe</th>
                    <th colSpan={2}>Couverture des heures</th>
                    <th colSpan={4}>Couverture des programmes</th>
                    <th colSpan={4}>Réalisation des TP</th>
                    <th colSpan={3} rowSpan={2}>Réussite des élèves</th>
                    <th colSpan={3} rowSpan={2}>Assiduité des enseignants</th>
                  </tr>
                  <tr>
                    <th rowSpan={2}>Heures dues</th><th rowSpan={2}>Heures faites</th>
                    <th colSpan={2}>Nombre de leçons</th><th colSpan={2}>Nombre de leçons digitalisées</th>
                    <th colSpan={2}>Nombre de TP</th><th colSpan={2}>Nombre de TP digitalisés</th>
                  </tr>
                  <tr>
                    {[0, 1, 2, 3].flatMap((i) => [<th key={`p${i}`}>Prévu</th>, <th key={`f${i}`}>Fait</th>])}
                    <th>Ayant composé</th><th>Moy ≥ 10/20</th><th>% de réussite</th>
                    <th>Effectif des enseignants</th><th>Effectif en poste</th><th>%</th>
                  </tr>
                </thead>
                <tbody>
                  {fiche.lignes.map((l) => (
                    <tr key={l.cle}>
                      <td className="col1">{l.libelle}<small>{l.classes.join(', ')}</small></td>
                      <td><Case {...props(l, 'heures_dues')} /></td>
                      <td><Case {...props(l, 'heures_faites')} /></td>
                      {PAIRES.map(([cle, prevu, fait]) => (
                        fiche.sans_tp && cle.startsWith('tp')
                          ? [<td key={prevu} className="so">—</td>, <td key={fait} className="so">—</td>]
                          : [<td key={prevu}><Case {...props(l, prevu)} /></td>, <td key={fait}><Case {...props(l, fait)} /></td>]
                      ))}
                      <td className="calc">{reussite(l.composes) ?? '-'}</td>
                      <td className="calc">{reussite(l.reussis) ?? '-'}</td>
                      <td className="calc"><Pourcent v={reussite(l.taux.reussite)} decimales={2} /></td>
                      <td><Case {...props(l, 'effectif')} /></td>
                      <td><Case {...props(l, 'en_poste')} /></td>
                      <td className="calc"><Pourcent v={l.taux.assiduite} /></td>
                    </tr>
                  ))}
                  <tr className="tot">
                    <td className="col1">Total</td>
                    <td>{heures(t.valeurs.heures_dues)}</td>
                    <td>{heures(t.valeurs.heures_faites)}</td>
                    {PAIRES.map(([cle, prevu, fait]) => [
                      <td key={prevu}>{fiche.sans_tp && cle.startsWith('tp') ? '—' : n0(t.valeurs[prevu])}</td>,
                      <td key={fait}>{fiche.sans_tp && cle.startsWith('tp') ? '—' : n0(t.valeurs[fait])}</td>,
                    ])}
                    <td>{reussite(t.composes) ?? '-'}</td>
                    <td>{reussite(t.reussis) ?? '-'}</td>
                    <td><Pourcent v={reussite(t.taux.reussite)} decimales={2} /></td>
                    <td>{n0(t.valeurs.effectif)}</td>
                    <td>{n0(t.valeurs.en_poste)}</td>
                    <td><Pourcent v={t.taux.assiduite} /></td>
                  </tr>
                </tbody>
              </table>
            </GrilleDefilante>
            <div className="fs-legende">
              {caseTp}
              <span><i className="k" style={{ border: '1px dashed #b9bbff' }} />proposé (emploi du temps, absences, trimestre précédent)</span>
              <span><i className="k" style={{ borderColor: '#696cff' }} />corrigé à la main · <b>×</b> pour revenir à la valeur proposée</span>
              <span><i className="k" style={{ background: '#fffbf1', borderColor: '#ffd98a' }} />à remplir</span>
              <span><i className="k" style={{ background: '#fafbfc' }} />calculé (notes, pourcentages)</span>
              <span className="ms-auto">Entrée : case suivante · Échap : annuler</span>
            </div>
            {!fiche.avec_resultats && (
              <div className="small text-muted mt-2"><i className="bx bx-info-circle me-1" />Réussite des élèves : pas encore de notes pour ce trimestre.</div>
            )}
          </div>
        </div>
      )}
      {!mobile && navigation}
    </>
  );
}
