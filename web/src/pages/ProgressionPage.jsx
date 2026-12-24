import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { useAuth } from '../context/AuthContext';
import { roleDe } from '../components/Layout';
import { PageHeader, useToast } from '../components/ui';
import Select from '../components/Select';
import Modal from '../components/Modal';
import BottomSheet from '../components/BottomSheet';
import GrilleDefilante from '../components/GrilleDefilante';
import { SkelListe } from '../components/Skeleton';
import { FOND_ETAT, useEstMobile } from '../lib/bilan';
import './bilan.css';

// Progression des enseignants (leçons et TP) pour le bilan pédagogique.
//   - Enseignant (« Ma progression ») : ses classes ; après chaque séquence,
//     4 chiffres par classe (leçons faites, dont digitalisées, TP faits, dont
//     digitalisés). Les prévus de l'année se saisissent une fois.
//   - Surveillant, Censeur, chef d'établissement (« Progressions ») : toutes
//     les classes, filtrables par enseignant ; ils corrigent aussi après la
//     clôture de la séquence.

const CHAMPS = ['lecons', 'lecons_digitalisees', 'tp', 'tp_digitalises'];
const VIDE = { lecons: 0, lecons_digitalisees: 0, tp: 0, tp_digitalises: 0 };

function sequenceParDefaut(liste) {
  const aujourdhui = new Date().toISOString().slice(0, 10);
  const enCours = liste.find((s) => s.date_debut && s.date_fin && s.date_debut <= aujourdhui && aujourdhui <= s.date_fin);
  if (enCours) return enCours;
  const commencees = liste.filter((s) => s.date_debut && s.date_debut <= aujourdhui);
  return commencees[commencees.length - 1] || liste.find((s) => !s.verrouillee) || liste[0];
}

function PrevusModal({ ligne, annee, onClose, onSaved }) {
  const toast = useToast();
  const [v, setV] = useState({ ...VIDE, ...(ligne.prevus || {}) });
  const [occupe, setOccupe] = useState(false);
  const champ = (cle, label, aide) => (
    <div className="col-6">
      <label className="form-label" htmlFor={`prevu-${cle}`}>{label}</label>
      <input id={`prevu-${cle}`} type="number" min="0" max="1000" className="form-control" value={v[cle]}
        onChange={(e) => setV({ ...v, [cle]: e.target.value === '' ? '' : Math.max(0, Number(e.target.value)) })} />
      {aide && <div className="form-text">{aide}</div>}
    </div>
  );
  return (
    <Modal
      title={<><i className="bx bx-target-lock text-primary me-2" />Prévus pour l'année</>}
      subtitle={`${ligne.classe} · ${ligne.matiere}`}
      size=""
      onClose={onClose}
      onSubmit={async () => {
        setOccupe(true);
        try {
          const valeurs = await api.put(`/progressions/prevus/${ligne.matiere_classe_id}`, { annee_scolaire_id: Number(annee), ...v });
          onSaved(valeurs);
        } catch (e) {
          toast(e.message, 'error');
          setOccupe(false);
        }
      }}
      footer={(
        <>
          <button type="button" className="btn btn-outline-secondary" onClick={onClose}>Annuler</button>
          <button type="submit" className="btn btn-primary" disabled={occupe}>Enregistrer</button>
        </>
      )}
    >
      <div className="row g-3">
        {champ('lecons', 'Leçons prévues')}
        {champ('lecons_digitalisees', 'dont digitalisées')}
        {champ('tp', 'TP prévus', 'Mettez 0 pour une matière sans TP.')}
        {champ('tp_digitalises', 'dont digitalisés')}
      </div>
    </Modal>
  );
}

function Pas({ libelle, aide, valeur, onChange, desactive, maxi }) {
  return (
    <div className="pas-ligne">
      <div>{libelle}{aide && <small>{aide}</small>}</div>
      <div className="pas-ctl">
        <button type="button" disabled={desactive || valeur <= 0} onClick={() => onChange(valeur - 1)} aria-label={`${libelle} : moins un`}>−</button>
        <b>{valeur}</b>
        <button type="button" disabled={desactive || (maxi !== undefined && valeur >= maxi)} onClick={() => onChange(valeur + 1)} aria-label={`${libelle} : plus un`}>+</button>
      </div>
    </div>
  );
}

function FeuilleSaisie({ ligne, ouvert, verrou, onClose, onEnregistrer, onPrevus }) {
  const [v, setV] = useState({ ...VIDE, ...(ligne?.sequence || {}) });
  useEffect(() => { if (ligne) setV({ ...VIDE, ...(ligne.sequence || {}) }); }, [ligne]);
  if (!ligne) return null;
  const sansTp = ligne.prevus && !ligne.prevus.tp;
  const avant = (cle) => (ligne.cumul[cle] || 0) - (ligne.sequence?.[cle] || 0);
  return (
    <BottomSheet open={ouvert} onClose={onClose} title={`${ligne.classe} · ${ligne.matiere}`}>
      {!ligne.prevus ? (
        <div className="text-center py-3">
          <p className="text-muted small">Saisissez d'abord ce qui est prévu pour l'année.</p>
          <button type="button" className="btn btn-primary" onClick={onPrevus}>Saisir les prévus</button>
        </div>
      ) : (
        <>
          <Pas libelle="Leçons faites" aide={`cumul : ${avant('lecons') + v.lecons} / ${ligne.prevus.lecons}`} valeur={v.lecons} desactive={verrou}
            onChange={(n) => setV({ ...v, lecons: n, lecons_digitalisees: Math.min(v.lecons_digitalisees, n) })} />
          <Pas libelle="dont digitalisées" valeur={v.lecons_digitalisees} maxi={v.lecons} desactive={verrou}
            onChange={(n) => setV({ ...v, lecons_digitalisees: n })} />
          {!sansTp && (
            <>
              <Pas libelle="TP faits" aide={`cumul : ${avant('tp') + v.tp} / ${ligne.prevus.tp}`} valeur={v.tp} desactive={verrou}
                onChange={(n) => setV({ ...v, tp: n, tp_digitalises: Math.min(v.tp_digitalises, n) })} />
              <Pas libelle="dont digitalisés" valeur={v.tp_digitalises} maxi={v.tp} desactive={verrou}
                onChange={(n) => setV({ ...v, tp_digitalises: n })} />
            </>
          )}
          <button type="button" className="btn btn-link btn-sm px-0" onClick={onPrevus}><i className="bx bx-target-lock me-1" />Prévus de l'année : {ligne.prevus.lecons} leçons · {ligne.prevus.tp} TP</button>
          <button type="button" className="btn btn-primary w-100 mt-2" disabled={verrou} onClick={() => onEnregistrer(ligne, v)}>Enregistrer</button>
        </>
      )}
    </BottomSheet>
  );
}

function ChampNombre({ valeur, onCommit, desactive, manque }) {
  const [v, setV] = useState(valeur ?? '');
  useEffect(() => { setV(valeur ?? ''); }, [valeur]);
  return (
    <input
      type="number" min="0" max="1000" inputMode="numeric"
      className={`form-control form-control-sm progression-champ${manque ? ' manque' : ''}`}
      value={v}
      placeholder={manque ? '?' : ''}
      disabled={desactive}
      onChange={(e) => setV(e.target.value)}
      onBlur={() => { if (String(v) !== String(valeur ?? '')) onCommit(v === '' ? 0 : Number(v)); }}
    />
  );
}

export default function ProgressionPage() {
  const toast = useToast();
  const { user, activeEtablissementId } = useAuth();
  const enseignant = roleDe(user) === 'Enseignant';
  const mobile = useEstMobile();
  const [annee, setAnnee] = useState('');
  const [sequences, setSequences] = useState([]);
  const [sequence, setSequence] = useState('');
  const [enseignants, setEnseignants] = useState([]);
  const [filtreEns, setFiltreEns] = useState('');
  const [data, setData] = useState(null);
  const [erreur, setErreur] = useState('');
  const [prevus, setPrevus] = useState(null);
  const [feuille, setFeuille] = useState(null);

  useEffect(() => {
    api.get('/censeur/mon-espace').then((p) => {
      const liste = p.annees_scolaires || [];
      setAnnee(String((liste.find((a) => a.active) || liste[0])?.id ?? ''));
    }).catch((e) => toast(`Années scolaires : ${e.message}`, 'error'));
    if (!enseignant) api.get('/progressions/enseignants').then(setEnseignants).catch(() => setEnseignants([]));
  }, [toast, enseignant, activeEtablissementId]);

  useEffect(() => {
    if (!annee) return;
    api.get(`/progressions/sequences?annee_scolaire_id=${annee}`).then((liste) => {
      setSequences(liste || []);
      setSequence((s) => ((liste || []).some((x) => String(x.id) === s) ? s : String(sequenceParDefaut(liste || [])?.id ?? '')));
    }).catch((e) => toast(`Séquences : ${e.message}`, 'error'));
  }, [annee, toast]);

  const charger = useCallback(async () => {
    if (!annee || !sequence) return;
    try {
      const d = await api.get(`/progressions/?annee_scolaire_id=${annee}&sequence_id=${sequence}${filtreEns ? `&enseignant_id=${filtreEns}` : ''}`);
      setData(d);
      setErreur('');
    } catch (e) {
      setErreur(e.message);
    }
  }, [annee, sequence, filtreEns]);

  useEffect(() => { setData(null); charger(); }, [charger]);

  const verrou = Boolean(data?.sequence.verrouillee && !data?.peut_corriger_verrou);

  const majLigne = (mcId, maj) => setData((d) => ({ ...d, lignes: d.lignes.map((l) => (l.matiere_classe_id === mcId ? { ...l, ...maj } : l)) }));

  const enregistrer = async (ligne, valeurs) => {
    try {
      const v = await api.put(`/progressions/sequence/${ligne.matiere_classe_id}`, { sequence_id: Number(sequence), ...valeurs });
      const cumul = Object.fromEntries(CHAMPS.map((k) => [k, (ligne.cumul[k] || 0) - (ligne.sequence?.[k] || 0) + v[k]]));
      majLigne(ligne.matiere_classe_id, { sequence: v, cumul, saisi: true });
      setFeuille(null);
      if (mobile) toast('Progression enregistrée', 'success');
    } catch (e) {
      toast(e.message, 'error');
    }
  };

  const commitChamp = (ligne, cle, valeur) => {
    const base = { ...VIDE, ...(ligne.sequence || {}), [cle]: valeur };
    if (cle === 'lecons') base.lecons_digitalisees = Math.min(base.lecons_digitalisees, valeur);
    if (cle === 'tp') base.tp_digitalises = Math.min(base.tp_digitalises, valeur);
    enregistrer(ligne, base);
  };

  const seq = sequences.find((s) => String(s.id) === sequence);
  const aSaisir = data?.lignes.filter((l) => !l.saisi).length || 0;
  const titre = enseignant ? 'Ma progression' : 'Progressions des enseignants';

  return (
    <>
      <PageHeader title={titre} subtitle={enseignant ? 'Leçons et TP faits pendant chaque séquence, pour le bilan pédagogique' : 'Leçons et TP déclarés par les enseignants ; vous pouvez compléter ou corriger'} />
      <div className="card mb-3">
        <div className="card-body py-3 d-flex flex-wrap align-items-end gap-3">
          <div>
            <label className="form-label">Séquence</label>
            <Select className="form-select form-select-sm" style={{ minWidth: 220 }} value={sequence} onChange={(e) => setSequence(e.target.value)}>
              {sequences.length ? sequences.map((s) => <option key={s.id} value={s.id}>{s.libelle}{s.trimestre ? ` (${s.trimestre})` : ''}{s.verrouillee ? ' — clôturée' : ''}</option>) : <option value="">Aucune séquence</option>}
            </Select>
          </div>
          {!enseignant && (
            <div>
              <label className="form-label">Enseignant</label>
              <Select className="form-select form-select-sm" style={{ minWidth: 220 }} value={filtreEns} onChange={(e) => setFiltreEns(e.target.value)}>
                <option value="">Tous les enseignants</option>
                {enseignants.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
              </Select>
            </div>
          )}
          {data && (
            <span className={`badge ms-auto ${aSaisir ? 'bg-label-warning' : 'bg-label-success'}`}>
              {aSaisir ? `${aSaisir} classe${aSaisir > 1 ? 's' : ''} à saisir` : 'Tout est saisi'}
              {seq?.date_fin && !seq.verrouillee ? ` · avant le ${new Date(seq.date_fin).toLocaleDateString('fr-FR')}` : ''}
            </span>
          )}
        </div>
      </div>

      {data?.sequence.verrouillee && (
        <div className={`alert ${verrou ? 'alert-secondary' : 'alert-info'} small`}>
          <i className="bx bx-lock-alt me-1" />
          {verrou ? 'Cette séquence est clôturée : votre progression est en lecture seule. Le censeur peut encore la corriger.' : 'Séquence clôturée : vous pouvez encore corriger les progressions.'}
        </div>
      )}

      {erreur ? <div className="alert alert-warning">{erreur}</div> : !data ? (
        <div className="card"><SkelListe lignes={5} label="Chargement…" className="px-3 py-2" /></div>
      ) : !data.lignes.length ? (
        <div className="card"><div className="card-body text-center text-muted py-5">Aucune classe affectée.</div></div>
      ) : mobile ? (
        data.lignes.map((l) => {
          const x = l.prevus?.lecons ? l.cumul.lecons / l.prevus.lecons : null;
          return (
            <button type="button" key={l.matiere_classe_id} className={`bilan-fiche w-100 text-start${!l.saisi ? ' border-warning' : ''}`} onClick={() => setFeuille(l)}>
              <div className="h">{l.classe} · {l.matiere}
                <span className={`badge droite ${!l.prevus ? 'bg-label-secondary' : l.saisi ? 'bg-label-success' : 'bg-label-warning'}`}>{!l.prevus ? 'Prévus manquants' : l.saisi ? 'Saisi' : 'À saisir'}</span>
              </div>
              {!enseignant && <div className="small text-muted mb-1">{l.enseignant}</div>}
              {x !== null && (
                <div className="bilan-fl">
                  <span className="n">Leçons</span>
                  <span className="b"><b style={{ width: `${Math.min(100, x * 100)}%`, background: FOND_ETAT.ok }} /></span>
                  <span className="val">{l.cumul.lecons}/{l.prevus.lecons}</span>
                  <span className="pc">{Math.round(x * 100)}%</span>
                </div>
              )}
            </button>
          );
        })
      ) : (
        <div className="card">
          <div className="card-header py-2 small text-muted">Fait pendant la séquence {data.sequence.libelle} · enregistrement automatique à la sortie de chaque case</div>
          <GrilleDefilante>
            <table className="bilan-grille">
              <thead>
                <tr>
                  <th className="col1" rowSpan={2}>Classe · matière</th>
                  {!enseignant && <th rowSpan={2}>Enseignant</th>}
                  <th colSpan={2}>Leçons faites</th>
                  <th colSpan={2}>TP faits</th>
                  <th colSpan={3}>Cumul depuis la rentrée</th>
                  <th rowSpan={2}>État</th>
                </tr>
                <tr>
                  <th>En classe</th><th>dont digitalisées</th><th>En atelier</th><th>dont digitalisés</th>
                  <th>Leçons</th><th>TP</th><th>Prévus (année)</th>
                </tr>
              </thead>
              <tbody>
                {data.lignes.map((l) => {
                  const sansTp = l.prevus && !l.prevus.tp;
                  const s = l.sequence || {};
                  const manque = Boolean(l.prevus) && !l.saisi && !verrou;
                  return (
                    <tr key={l.matiere_classe_id}>
                      <td className="col1">{l.classe} · {l.matiere}</td>
                      {!enseignant && <td className="text-start">{l.enseignant}</td>}
                      {!l.prevus ? (
                        <td colSpan={4}><span className="badge bg-label-info"><i className="bx bx-info-circle me-1" />Saisissez d'abord les prévus de l'année</span></td>
                      ) : (
                        <>
                          <td><ChampNombre valeur={s.lecons} manque={manque} desactive={verrou} onCommit={(n) => commitChamp(l, 'lecons', n)} /></td>
                          <td><ChampNombre valeur={s.lecons_digitalisees} manque={manque} desactive={verrou} onCommit={(n) => commitChamp(l, 'lecons_digitalisees', n)} /></td>
                          <td>{sansTp ? '—' : <ChampNombre valeur={s.tp} manque={manque} desactive={verrou} onCommit={(n) => commitChamp(l, 'tp', n)} />}</td>
                          <td>{sansTp ? '—' : <ChampNombre valeur={s.tp_digitalises} manque={manque} desactive={verrou} onCommit={(n) => commitChamp(l, 'tp_digitalises', n)} />}</td>
                        </>
                      )}
                      <td>{l.prevus ? `${l.cumul.lecons} / ${l.prevus.lecons}` : '—'}</td>
                      <td>{l.prevus && l.prevus.tp ? `${l.cumul.tp} / ${l.prevus.tp}` : '—'}</td>
                      <td>
                        <button type="button" className={`btn btn-sm ${l.prevus ? 'btn-link px-0' : 'btn-primary'}`} onClick={() => setPrevus(l)}>
                          {l.prevus ? <>{l.prevus.lecons} leçons · {l.prevus.tp} TP <i className="bx bx-pencil" /></> : 'Saisir les prévus'}
                        </button>
                      </td>
                      <td>
                        <span className={`badge ${!l.prevus ? 'bg-label-secondary' : l.saisi ? 'bg-label-success' : 'bg-label-warning'}`}>
                          {!l.prevus ? 'Prévus manquants' : l.saisi ? 'Saisi' : 'À saisir'}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </GrilleDefilante>
        </div>
      )}

      <FeuilleSaisie ligne={feuille} ouvert={Boolean(feuille)} verrou={verrou} onClose={() => setFeuille(null)} onEnregistrer={enregistrer}
        onPrevus={() => { setPrevus(feuille); setFeuille(null); }} />
      {prevus && (
        <PrevusModal ligne={prevus} annee={annee} onClose={() => setPrevus(null)}
          onSaved={(v) => { majLigne(prevus.matiere_classe_id, { prevus: v }); setPrevus(null); toast('Prévus enregistrés', 'success'); }} />
      )}
    </>
  );
}
