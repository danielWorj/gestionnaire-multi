import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { formatDate, IconBtn, useConfirm, useToast } from './ui';
import Select from './Select';
import Modal from './Modal';
import { SkelListe } from './Skeleton';

// Réglages du bilan pédagogique (onglet « Filières & bilan » de la
// Configuration, cf. server/services/filiere_services.py) :
//   - filières (ESF, COME…) et leur regroupement (INDUS…) : la synthèse du
//     bilan regroupe les disciplines par filière ; sans filière, une seule liste ;
//   - type de chaque matière (enseignement général ou professionnel) : les
//     matières générales forment le bloc « Enseignement général » ;
//   - jours non travaillés (fériés, congés) retirés des heures dues ;
//   - dates des trimestres, qui bornent le calcul des heures dues.

function FiliereModal({ filiere, onClose, onSaved }) {
  const toast = useToast();
  const [f, setF] = useState({ code: filiere?.code || '', libelle: filiere?.libelle || '', regroupement: filiere?.regroupement || '' });
  const [occupe, setOccupe] = useState(false);
  return (
    <Modal
      title={filiere ? `Modifier la filière ${filiere.code}` : 'Nouvelle filière'}
      size=""
      onClose={onClose}
      onSubmit={async () => {
        setOccupe(true);
        try {
          const r = filiere ? await api.put(`/bilan/configuration/filieres/${filiere.id}`, f) : await api.post('/bilan/configuration/filieres', f);
          onSaved(r);
        } catch (e) {
          toast(e.message, 'error');
          setOccupe(false);
        }
      }}
      footer={(
        <>
          <button type="button" className="btn btn-outline-secondary" onClick={onClose}>Annuler</button>
          <button type="submit" className="btn btn-primary" disabled={occupe || !f.code.trim()}>Enregistrer</button>
        </>
      )}
    >
      <div className="row g-3">
        <div className="col-sm-4">
          <label className="form-label" htmlFor="fil-code">Code *</label>
          <input id="fil-code" className="form-control text-uppercase" maxLength={20} value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} placeholder="ESF" />
        </div>
        <div className="col-sm-8">
          <label className="form-label" htmlFor="fil-lib">Libellé</label>
          <input id="fil-lib" className="form-control" maxLength={150} value={f.libelle} onChange={(e) => setF({ ...f, libelle: e.target.value })} placeholder="Économie sociale et familiale" />
        </div>
        <div className="col-12">
          <label className="form-label" htmlFor="fil-reg">Regroupement (facultatif)</label>
          <input id="fil-reg" className="form-control text-uppercase" maxLength={50} value={f.regroupement} onChange={(e) => setF({ ...f, regroupement: e.target.value })} placeholder="INDUS" />
          <div className="form-text">Les filières d'un même regroupement ont un total commun dans la synthèse (ex. « TOTAL INDUS »).</div>
        </div>
        {!filiere && <div className="col-12 small text-muted">Les classes sans filière dont le nom commence par ce code (ESF1, 2nde ESF…) y seront rattachées.</div>}
      </div>
    </Modal>
  );
}

export default function ConfigBilan({ annees }) {
  const toast = useToast();
  const [confirmer, confirmation] = useConfirm();
  const [annee, setAnnee] = useState('');
  const [data, setData] = useState(null);
  const [modal, setModal] = useState(null);
  const [jour, setJour] = useState({ date: '', date_fin: '', libelle: '' });

  const anneeEff = annees.some((a) => String(a.id) === annee) ? annee : String((annees.find((a) => a.active) || annees[0])?.id ?? '');

  const charger = useCallback(() => {
    api.get(`/bilan/configuration${anneeEff ? `?annee_scolaire_id=${anneeEff}` : ''}`).then(setData).catch((e) => toast(e.message, 'error'));
  }, [anneeEff, toast]);
  useEffect(() => { charger(); }, [charger]);

  const action = async (fn, message) => {
    try {
      await fn();
      if (message) toast(message, 'success');
      charger();
    } catch (e) { toast(e.message, 'error'); }
  };

  if (!data) return <div className="card"><SkelListe lignes={6} label="Chargement…" className="px-3 py-2" /></div>;

  const parFiliere = (id) => data.classes.filter((c) => c.filiere_id === id);
  const sansFiliere = data.classes.filter((c) => !c.filiere_id);
  const professionnelles = data.matieres.filter((m) => m.type_enseignement === 'professionnel').length;

  return (
    <div className="row g-3">
      <div className="col-xl-7">
        <div className="card mb-3">
          <div className="card-header d-flex align-items-center py-3">
            <h6 className="mb-0 me-auto"><i className="bx bx-git-branch me-1" />Filières</h6>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setModal({})}><i className="bx bx-plus me-1" />Nouvelle filière</button>
          </div>
          <div className="card-body pt-0">
            {!data.filieres.length ? (
              <p className="text-muted small mb-0">
                Aucune filière : la synthèse du bilan présente toutes les disciplines en une seule liste. Créez des filières (ESF, COME, ELEQ…)
                pour obtenir un bloc par filière, comme dans les établissements techniques.
              </p>
            ) : data.filieres.map((f) => (
              <div key={f.id} className="border rounded p-2 mb-2">
                <div className="d-flex align-items-center gap-2">
                  <strong>{f.code}</strong>
                  {f.libelle && <span className="text-muted small">{f.libelle}</span>}
                  {f.regroupement && <span className="badge bg-label-info">{f.regroupement}</span>}
                  <span className="ms-auto" />
                  <IconBtn icon="bx-edit-alt" title="Modifier" onClick={() => setModal({ filiere: f })} />
                  <IconBtn icon="bx-trash" title="Supprimer" danger onClick={async () => {
                    if (await confirmer(`Les classes de ${f.code} n'auront plus de filière.`, { title: `Supprimer la filière ${f.code} ?` })) {
                      action(() => api.del(`/bilan/configuration/filieres/${f.id}`), 'Filière supprimée');
                    }
                  }} />
                </div>
                <div className="small mt-1">
                  {parFiliere(f.id).length ? parFiliere(f.id).map((c) => (
                    <span key={c.id} className="badge bg-label-secondary me-1 mb-1">
                      {c.label}
                      <button type="button" className="btn-close ms-1" style={{ fontSize: '0.5rem' }} aria-label={`Retirer ${c.label}`}
                        onClick={() => action(() => api.put(`/bilan/configuration/classes/${c.id}`, { filiere_id: null }))} />
                    </span>
                  )) : <span className="text-muted">Aucune classe</span>}
                </div>
              </div>
            ))}
            {data.filieres.length > 0 && (
              <>
                <h6 className="small text-muted mt-3 mb-2">Classes sans filière ({sansFiliere.length}) — elles comptent dans l'enseignement général</h6>
                {sansFiliere.map((c) => (
                  <div key={c.id} className="d-flex align-items-center gap-2 mb-1">
                    <span className="small flex-grow-1">{c.label}</span>
                    <Select className="form-select form-select-sm" style={{ width: 180 }} value="" aria-label={`Filière de ${c.label}`}
                      onChange={(e) => e.target.value && action(() => api.put(`/bilan/configuration/classes/${c.id}`, { filiere_id: Number(e.target.value) }))}>
                      <option value="">Rattacher à…</option>
                      {data.filieres.map((f) => <option key={f.id} value={f.id}>{f.code}</option>)}
                    </Select>
                  </div>
                ))}
              </>
            )}
          </div>
        </div>

        <div className="card">
          <div className="card-header py-3">
            <h6 className="mb-0"><i className="bx bx-book-open me-1" />Type des matières</h6>
            <div className="small text-muted">{professionnelles} matière(s) professionnelle(s) · les autres forment l'enseignement général</div>
          </div>
          <div className="card-body pt-0" style={{ maxHeight: 420, overflowY: 'auto' }}>
            {data.matieres.map((m) => (
              <div key={m.id} className="d-flex align-items-center gap-2 py-1 border-bottom">
                <span className="small flex-grow-1">{m.libelle}</span>
                <div className="btn-group btn-group-sm" role="group" aria-label={`Type de ${m.libelle}`}>
                  {[['general', 'Général'], ['professionnel', 'Professionnel']].map(([v, l]) => (
                    <button key={v} type="button" className={`btn ${m.type_enseignement === v ? 'btn-primary' : 'btn-outline-secondary'}`}
                      onClick={() => m.type_enseignement !== v && action(() => api.put(`/bilan/configuration/matieres/${m.id}`, { type_enseignement: v }))}>{l}</button>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="col-xl-5">
        <div className="card mb-3">
          <div className="card-header py-3 d-flex align-items-center gap-2">
            <h6 className="mb-0 me-auto"><i className="bx bx-calendar-x me-1" />Calendrier des heures dues</h6>
            <Select className="form-select form-select-sm" style={{ width: 150 }} value={anneeEff} onChange={(e) => setAnnee(e.target.value)} aria-label="Année scolaire">
              {annees.map((a) => <option key={a.id} value={a.id}>{a.libelle}</option>)}
            </Select>
          </div>
          <div className="card-body pt-0">
            <p className="small text-muted">
              Les heures dues sont calculées d'après l'emploi du temps, sur les jours de classe des trimestres, moins les jours non travaillés.
              Elles restent modifiables dans le bilan.
            </p>
            <h6 className="small fw-semibold">Trimestres</h6>
            {data.trimestres.map((t) => (
              <div key={t.id} className="d-flex small py-1 border-bottom">
                <span className="flex-grow-1">{t.libelle}</span>
                {t.date_debut && t.date_fin ? <span>{formatDate(t.date_debut)} → {formatDate(t.date_fin)}</span>
                  : <span className="text-warning">Dates manquantes (11 semaines retenues)</span>}
              </div>
            ))}
            <div className="small text-muted mt-1 mb-3">Les dates se règlent dans l'onglet « Années scolaires & Séquences ».</div>

            <h6 className="small fw-semibold">Jours non travaillés</h6>
            <form className="row g-2 mb-2" onSubmit={(e) => {
              e.preventDefault();
              action(async () => {
                const r = await api.post('/bilan/configuration/jours', { annee_scolaire_id: Number(anneeEff), ...jour });
                toast(`${r.ajoutes} jour(s) ajouté(s)`, 'success');
                setJour({ date: '', date_fin: '', libelle: '' });
              });
            }}>
              <div className="col-6"><input type="date" className="form-control form-control-sm" required value={jour.date} onChange={(e) => setJour({ ...jour, date: e.target.value })} aria-label="Du" /></div>
              <div className="col-6"><input type="date" className="form-control form-control-sm" value={jour.date_fin} min={jour.date} onChange={(e) => setJour({ ...jour, date_fin: e.target.value })} aria-label="Au (facultatif)" title="Au (facultatif, pour des congés)" /></div>
              <div className="col-8"><input className="form-control form-control-sm" maxLength={100} placeholder="Fête nationale, congés…" value={jour.libelle} onChange={(e) => setJour({ ...jour, libelle: e.target.value })} aria-label="Libellé" /></div>
              <div className="col-4"><button type="submit" className="btn btn-outline-primary btn-sm w-100" disabled={!anneeEff}>Ajouter</button></div>
            </form>
            {!data.jours_non_travailles.length ? <div className="small text-muted">Aucun jour non travaillé.</div> : data.jours_non_travailles.map((j) => (
              <div key={j.id} className="d-flex align-items-center small py-1 border-bottom">
                <span className="me-2">{formatDate(j.date)}</span>
                <span className="flex-grow-1 text-muted">{j.libelle}</span>
                <IconBtn icon="bx-x" title="Retirer" danger onClick={() => action(() => api.del(`/bilan/configuration/jours/${j.id}`))} />
              </div>
            ))}
          </div>
        </div>
      </div>

      {modal && (
        <FiliereModal filiere={modal.filiere} onClose={() => setModal(null)}
          onSaved={(r) => {
            setModal(null);
            toast(r?.classes_rattachees ? `Filière créée, ${r.classes_rattachees} classe(s) rattachée(s)` : 'Filière enregistrée', 'success');
            charger();
          }} />
      )}
      {confirmation}
    </div>
  );
}
