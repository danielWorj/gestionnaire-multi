import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { useAuth } from '../context/AuthContext';
import { PageHeader, useConfirm, useToast } from '../components/ui';
import Select from '../components/Select';
import Modal from '../components/Modal';
import GrilleDefilante from '../components/GrilleDefilante';
import { SkelListe } from '../components/Skeleton';
import { fr, useEstMobile } from '../lib/bilan';
import './bilan.css';

// Absences des enseignants (cf. server/services/absence_enseignant_services.py),
// saisies par le censeur, le surveillant ou le chef d'établissement. Elles
// alimentent « heures faites » et « assiduité » de la synthèse du bilan.
// Signaler : une date, un enseignant, puis on coche ses cours manqués ce
// jour-là (tirés de l'emploi du temps) ; une durée libre reste possible.

const aujourdhui = () => new Date().toISOString().slice(0, 10);
const dateFr = (iso) => (iso ? new Date(`${iso}T00:00:00`).toLocaleDateString('fr-FR', { weekday: 'short', day: '2-digit', month: 'short' }) : '');

function trimestreDuJour(trimestres) {
  const j = aujourdhui();
  return trimestres.find((t) => t.date_debut && t.date_fin && t.date_debut <= j && j <= t.date_fin);
}

function SignalerModal({ annee, enseignants, initial, onClose, onSaved }) {
  const toast = useToast();
  const [date, setDate] = useState(aujourdhui());
  const [enseignant, setEnseignant] = useState(initial ? String(initial) : '');
  const [cours, setCours] = useState(null);
  const [coches, setCoches] = useState({});
  const [libre, setLibre] = useState({ actif: false, mc: '', heures: 1 });
  const [justifiee, setJustifiee] = useState(false);
  const [motif, setMotif] = useState('');
  const [occupe, setOccupe] = useState(false);

  useEffect(() => {
    setCours(null);
    setCoches({});
    if (!enseignant || !date) return;
    api.get(`/absences-enseignants/cours?annee_scolaire_id=${annee}&enseignant_id=${enseignant}&date=${date}`)
      .then(setCours)
      .catch((e) => { toast(e.message, 'error'); setCours({ cours: [], matieres_classe: [] }); });
  }, [annee, enseignant, date, toast]);

  const cle = (c) => `${c.matiere_classe_id}:${c.creneau_id}`;
  const choisis = (cours?.cours || []).filter((c) => coches[cle(c)]);
  const total = choisis.reduce((s, c) => s + c.heures, 0) + (libre.actif && libre.mc ? Number(libre.heures) || 0 : 0);

  const enregistrer = async () => {
    const liste = choisis.map((c) => ({ matiere_classe_id: c.matiere_classe_id, creneau_id: c.creneau_id }));
    if (libre.actif && libre.mc) liste.push({ matiere_classe_id: Number(libre.mc), creneau_id: null, heures: Number(libre.heures) });
    if (!liste.length) { toast('Cochez au moins un cours manqué', 'error'); return; }
    setOccupe(true);
    try {
      const r = await api.post('/absences-enseignants/', {
        annee_scolaire_id: Number(annee), enseignant_id: Number(enseignant), date, cours: liste, justifiee, motif,
      });
      onSaved(r);
    } catch (e) {
      toast(e.message, 'error');
      setOccupe(false);
    }
  };

  return (
    <Modal
      title={<><i className="bx bx-user-x text-danger me-2" />Signaler une absence</>}
      subtitle="Cochez les cours que l'enseignant n'a pas assurés"
      size=""
      onClose={onClose}
      onSubmit={enregistrer}
      footer={(
        <>
          <span className="me-auto small text-muted">{total ? `${fr(total, 1)} h d'absence` : ''}</span>
          <button type="button" className="btn btn-outline-secondary" onClick={onClose}>Annuler</button>
          <button type="submit" className="btn btn-danger" disabled={occupe || !total}>Enregistrer</button>
        </>
      )}
    >
      <div className="row g-3">
        <div className="col-sm-5">
          <label className="form-label" htmlFor="abs-date">Date</label>
          <input id="abs-date" type="date" className="form-control" value={date} max={aujourdhui()} onChange={(e) => setDate(e.target.value)} />
        </div>
        <div className="col-sm-7">
          <label className="form-label">Enseignant</label>
          <Select className="form-select" value={enseignant} onChange={(e) => setEnseignant(e.target.value)}>
            <option value="">Choisir…</option>
            {enseignants.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
          </Select>
        </div>
        {enseignant && (
          <div className="col-12">
            <label className="form-label">Cours du {cours?.jour?.toLowerCase() || '…'} d'après l'emploi du temps</label>
            {!cours ? <SkelListe lignes={2} label="Chargement des cours…" /> : !cours.cours.length ? (
              <div className="small text-muted mb-2">Aucun cours à l'emploi du temps ce jour-là.</div>
            ) : cours.cours.map((c) => (
              <label key={cle(c)} className={`cours-case${c.deja_signale ? ' deja' : ''}${coches[cle(c)] ? ' on' : ''}`}>
                <input type="checkbox" className="form-check-input" disabled={c.deja_signale} checked={Boolean(coches[cle(c)])}
                  onChange={(e) => setCoches({ ...coches, [cle(c)]: e.target.checked })} />
                <span className="h">{c.horaire}</span>
                <span className="flex-grow-1">{c.libelle}</span>
                <span className="text-muted small">{c.deja_signale ? 'déjà signalé' : `${fr(c.heures, 1)} h`}</span>
              </label>
            ))}
            <div className="form-check mt-2">
              <input id="abs-libre" type="checkbox" className="form-check-input" checked={libre.actif} onChange={(e) => setLibre({ ...libre, actif: e.target.checked })} />
              <label htmlFor="abs-libre" className="form-check-label small">Cours hors emploi du temps (durée libre)</label>
            </div>
            {libre.actif && (
              <div className="d-flex gap-2 mt-2">
                <Select className="form-select form-select-sm" value={libre.mc} onChange={(e) => setLibre({ ...libre, mc: e.target.value })}>
                  <option value="">Classe · matière…</option>
                  {(cours?.matieres_classe || []).map((m) => <option key={m.id} value={m.id}>{m.libelle}</option>)}
                </Select>
                <div className="input-group input-group-sm" style={{ width: 120 }}>
                  <input type="number" min="0.5" max="12" step="0.5" className="form-control" value={libre.heures}
                    onChange={(e) => setLibre({ ...libre, heures: e.target.value })} aria-label="Durée en heures" />
                  <span className="input-group-text">h</span>
                </div>
              </div>
            )}
          </div>
        )}
        <div className="col-12">
          <div className="form-check form-switch">
            <input id="abs-just" type="checkbox" className="form-check-input" checked={justifiee} onChange={(e) => setJustifiee(e.target.checked)} />
            <label htmlFor="abs-just" className="form-check-label">Absence justifiée</label>
          </div>
        </div>
        <div className="col-12">
          <label className="form-label" htmlFor="abs-motif">Motif (facultatif)</label>
          <input id="abs-motif" className="form-control" maxLength={255} value={motif} onChange={(e) => setMotif(e.target.value)} placeholder="Maladie, mission, formation…" />
        </div>
      </div>
    </Modal>
  );
}

export default function AbsencesEnseignantsPage() {
  const toast = useToast();
  const [confirmer, confirmation] = useConfirm();
  const mobile = useEstMobile();
  const { activeEtablissementId } = useAuth();
  const [annee, setAnnee] = useState('');
  const [trimestre, setTrimestre] = useState(null);
  const [enseignants, setEnseignants] = useState([]);
  const [data, setData] = useState(null);
  const [erreur, setErreur] = useState('');
  const [modal, setModal] = useState(null);

  useEffect(() => {
    api.get('/censeur/mon-espace').then((p) => {
      const liste = p.annees_scolaires || [];
      setAnnee(String((liste.find((a) => a.active) || liste[0])?.id ?? ''));
    }).catch((e) => toast(`Années scolaires : ${e.message}`, 'error'));
    api.get('/absences-enseignants/enseignants').then(setEnseignants).catch(() => setEnseignants([]));
  }, [toast, activeEtablissementId]);

  const charger = useCallback(async () => {
    if (!annee) return;
    try {
      const d = await api.get(`/absences-enseignants/?annee_scolaire_id=${annee}${trimestre ? `&trimestre_id=${trimestre}` : ''}`);
      if (trimestre === null) {
        // Premier chargement : on se place sur le trimestre en cours s'il est daté.
        const t = trimestreDuJour(d.trimestres || []);
        if (t) {
          setTrimestre(String(t.id));
          return;
        }
        setTrimestre('');
      }
      setData(d);
      setErreur('');
    } catch (e) {
      setErreur(e.message);
    }
  }, [annee, trimestre]);

  useEffect(() => { charger(); }, [charger]);

  const basculer = async (a) => {
    try {
      await api.put(`/absences-enseignants/${a.id}`, { justifiee: !a.justifiee });
      charger();
    } catch (e) { toast(e.message, 'error'); }
  };

  const supprimer = async (a) => {
    if (!(await confirmer(`${a.enseignant} · ${a.cours} · ${dateFr(a.date)}`, { title: "Supprimer l'absence ?", confirmLabel: 'Supprimer' }))) return;
    try {
      await api.del(`/absences-enseignants/${a.id}`);
      toast('Absence supprimée', 'success');
      charger();
    } catch (e) { toast(e.message, 'error'); }
  };

  const tri = data?.trimestres || [];
  const recap = data?.recapitulatif || [];
  const avecAbsences = recap.filter((r) => r.absences > 0);

  return (
    <>
      <PageHeader title="Absences des enseignants" subtitle="Cours non assurés : ils sont retirés des heures faites et de l'assiduité du bilan pédagogique">
        <button type="button" className="btn btn-danger" onClick={() => setModal({})} disabled={!annee}>
          <i className="bx bx-plus me-1" />Signaler une absence
        </button>
      </PageHeader>

      <div className="card mb-3">
        <div className="card-body py-3 d-flex flex-wrap align-items-end gap-3">
          <div>
            <label className="form-label">Période</label>
            <Select className="form-select form-select-sm" style={{ minWidth: 200 }} value={trimestre ?? ''} onChange={(e) => setTrimestre(e.target.value)}>
              <option value="">Toute l'année</option>
              {tri.map((t) => <option key={t.id} value={t.id}>{t.libelle}</option>)}
            </Select>
          </div>
          {data && (
            <span className="small text-muted ms-auto">
              {avecAbsences.length} enseignant{avecAbsences.length > 1 ? 's' : ''} absent{avecAbsences.length > 1 ? 's' : ''} sur la période ·{' '}
              {fr(recap.reduce((s, r) => s + r.absences, 0), 1)} h perdues
            </span>
          )}
        </div>
      </div>

      {erreur ? <div className="alert alert-warning">{erreur}</div> : !data ? (
        <div className="card"><SkelListe lignes={5} label="Chargement…" className="px-3 py-2" /></div>
      ) : (
        <div className="row g-3">
          <div className="col-xl-7">
            <div className="card h-100">
              <div className="card-header py-3"><h6 className="mb-0">Assiduité par enseignant</h6></div>
              {!recap.length ? <div className="card-body text-muted small">Aucun cours programmé : complétez l'emploi du temps.</div> : mobile ? (
                <div className="card-body pt-0">
                  {recap.map((r) => (
                    <div key={r.enseignant_id} className="bilan-fiche">
                      <div className="h">{r.nom}<span className={`badge droite ${r.presence === null ? 'bg-label-secondary' : r.presence >= 95 ? 'bg-label-success' : r.presence >= 85 ? 'bg-label-warning' : 'bg-label-danger'}`}>{r.presence === null ? '—' : `${fr(r.presence, 1)} %`}</span></div>
                      <div className="small text-muted">{fr(r.absences, 1)} h d'absence{r.justifiees ? ` (dont ${fr(r.justifiees, 1)} h justifiées)` : ''} sur {fr(r.programmees, 1)} h programmées</div>
                    </div>
                  ))}
                </div>
              ) : (
                <GrilleDefilante hauteurMax={520}>
                  <table className="bilan-grille">
                    <thead>
                      <tr><th className="col1">Enseignant</th><th>Heures programmées</th><th>Absences</th><th>dont justifiées</th><th>Présence</th><th aria-label="Actions" /></tr>
                    </thead>
                    <tbody>
                      {recap.map((r) => (
                        <tr key={r.enseignant_id}>
                          <td className="col1">{r.nom}</td>
                          <td>{fr(r.programmees, 1)} h</td>
                          <td className={r.absences ? 'text-danger fw-semibold' : ''}>{r.absences ? `${fr(r.absences, 1)} h` : '—'}</td>
                          <td>{r.justifiees ? `${fr(r.justifiees, 1)} h` : '—'}</td>
                          <td>
                            {r.presence === null ? '—' : (
                              <span className={`badge ${r.presence >= 95 ? 'bg-label-success' : r.presence >= 85 ? 'bg-label-warning' : 'bg-label-danger'}`}>{fr(r.presence, 1)} %</span>
                            )}
                          </td>
                          <td><button type="button" className="btn btn-sm btn-link px-0" onClick={() => setModal({ enseignant: r.enseignant_id })}>Signaler</button></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </GrilleDefilante>
              )}
            </div>
          </div>
          <div className="col-xl-5">
            <div className="card h-100">
              <div className="card-header py-3"><h6 className="mb-0">Absences signalées</h6></div>
              <div className="card-body pt-0">
                {!data.absences.length ? <div className="text-muted small">Aucune absence signalée sur la période.</div> : data.absences.map((a) => (
                  <div key={a.id} className="d-flex align-items-start gap-2 py-2 border-bottom">
                    <div className="flex-grow-1 min-w-0">
                      <div className="fw-semibold small">{a.enseignant}</div>
                      <div className="small">{a.cours}</div>
                      <div className="small text-muted">
                        {dateFr(a.date)}{a.horaire ? ` · ${a.horaire}` : ''} · {fr(a.heures, 1)} h{a.motif ? ` · ${a.motif}` : ''}
                      </div>
                      {a.signale_par && <div className="small text-muted fst-italic">Signalé par {a.signale_par}</div>}
                    </div>
                    <button type="button" className={`badge border-0 ${a.justifiee ? 'bg-label-success' : 'bg-label-secondary'}`} onClick={() => basculer(a)} title="Changer : justifiée / non justifiée">
                      {a.justifiee ? 'Justifiée' : 'Non justifiée'}
                    </button>
                    <button type="button" className="btn btn-sm btn-icon btn-text-danger" onClick={() => supprimer(a)} aria-label="Supprimer"><i className="bx bx-trash" /></button>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {confirmation}
      {modal && (
        <SignalerModal annee={annee} enseignants={enseignants} initial={modal.enseignant} onClose={() => setModal(null)}
          onSaved={(r) => { setModal(null); toast(`${r.creees} cours signalé${r.creees > 1 ? 's' : ''} (${fr(r.heures, 1)} h)`, 'success'); charger(); }} />
      )}
    </>
  );
}
