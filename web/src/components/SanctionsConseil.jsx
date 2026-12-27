import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import { useToast } from './ui';
import Select from './Select';
import { SkelListe } from './Skeleton';
import { SANCTIONS, fr, useEstMobile } from '../lib/bilan';

// Sanctions décidées en conseil de classe (avertissement / blâme au travail
// et à la conduite), reprises dans le bilan pédagogique (colonnes B.T, AV.T,
// B.C, AV.C). Le travail est proposé d'après la moyenne (blâme < 6,
// avertissement de 6 à 8) ; le conseil confirme ou corrige, puis valide.

const BADGE = { blame: 'bg-label-danger', avertissement: 'bg-label-warning' };

export default function SanctionsConseil({ classes, trimestres }) {
  const toast = useToast();
  const mobile = useEstMobile();
  const [classe, setClasse] = useState('');
  const [trimestre, setTrimestre] = useState('');
  const [data, setData] = useState(null);
  const [erreur, setErreur] = useState('');
  const [modifie, setModifie] = useState(false);
  const [occupe, setOccupe] = useState(false);

  const classeEff = classes.some((c) => String(c.id) === classe) ? classe : String(classes[0]?.id ?? '');
  const trimEff = trimestres.some((t) => t.id === trimestre) ? trimestre : trimestres[0]?.id ?? '';

  useEffect(() => {
    if (!classeEff || !trimEff) return undefined;
    let annule = false;
    setData(null);
    setModifie(false);
    api.get(`/conseil/sanctions?classe_id=${classeEff}&trimestre_id=${trimEff}`)
      .then((d) => { if (!annule) { setData(d); setErreur(''); } })
      .catch((e) => { if (!annule) setErreur(e.message); });
    return () => { annule = true; };
  }, [classeEff, trimEff]);

  const changer = (iid, champ, valeur) => {
    setData((d) => ({ ...d, eleves: d.eleves.map((e) => (e.inscription_id === iid ? { ...e, [champ]: valeur || null } : e)) }));
    setModifie(true);
  };

  const valider = async () => {
    setOccupe(true);
    try {
      await api.put('/conseil/sanctions', {
        classe_id: Number(classeEff), trimestre_id: Number(trimEff),
        eleves: data.eleves.map((e) => ({ inscription_id: e.inscription_id, travail: e.travail, conduite: e.conduite })),
      });
      setData((d) => ({ ...d, valide: true, eleves: d.eleves.map((e) => ({ ...e, valide: true })) }));
      setModifie(false);
      toast('Sanctions validées : elles figurent dans le bilan pédagogique', 'success');
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setOccupe(false);
    }
  };

  const compte = (champ, v) => data?.eleves.filter((e) => e[champ] === v).length || 0;
  const choix = (e, champ) => (
    <Select className="form-select form-select-sm" style={{ minWidth: 150 }} value={e[champ] || ''} onChange={(ev) => changer(e.inscription_id, champ, ev.target.value)}
      aria-label={`${champ === 'travail' ? 'Travail' : 'Conduite'} : ${e.nom}`}>
      {SANCTIONS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
    </Select>
  );

  return (
    <>
      <div className="card mb-3">
        <div className="card-body py-3 d-flex flex-wrap align-items-end gap-3">
          <div>
            <label className="form-label">Classe</label>
            <Select className="form-select form-select-sm" style={{ minWidth: 200 }} value={classeEff} onChange={(e) => setClasse(e.target.value)} disabled={!classes.length}>
              {classes.length ? classes.map((c) => <option key={c.id} value={c.id}>{c.nom_court || c.label}</option>) : <option value="">Aucune classe</option>}
            </Select>
          </div>
          <div>
            <label className="form-label">Trimestre</label>
            <Select className="form-select form-select-sm" style={{ minWidth: 180 }} value={trimEff} onChange={(e) => setTrimestre(e.target.value)} disabled={!trimestres.length}>
              {trimestres.length ? trimestres.map((t) => <option key={t.id} value={t.id}>{t.libelle}</option>) : <option value="">Aucun trimestre</option>}
            </Select>
          </div>
          {data && (
            <span className={`badge ${data.valide && !modifie ? 'bg-label-success' : 'bg-label-warning'}`}>
              {data.valide && !modifie ? 'Validé par le conseil' : 'À valider'}
            </span>
          )}
          <button type="button" className="btn btn-primary btn-sm ms-auto" disabled={!data || occupe || (data.valide && !modifie) || !data.eleves.length} onClick={valider}>
            {occupe ? <span className="spinner-border spinner-border-sm me-1" /> : <i className="bx bx-check me-1" />}Valider les décisions
          </button>
        </div>
      </div>

      {erreur ? <div className="alert alert-warning">{erreur}</div> : !data ? (
        <div className="card"><SkelListe lignes={8} label="Chargement des élèves…" className="px-3 py-2" /></div>
      ) : !data.eleves.length ? (
        <div className="card"><div className="card-body text-center text-muted py-5">Aucun élève dans cette classe.</div></div>
      ) : (
        <div className="card">
          <div className="card-header py-2 small text-muted">
            Travail proposé d'après la moyenne du trimestre (blâme sous 6, avertissement de 6 à 8) ; la conduite est décidée par le conseil.
            {' '}Travail : {compte('travail', 'blame')} blâme(s), {compte('travail', 'avertissement')} avertissement(s) · Conduite : {compte('conduite', 'blame')} blâme(s), {compte('conduite', 'avertissement')} avertissement(s).
          </div>
          {mobile ? (
            <div className="card-body pt-2">
              {data.eleves.map((e) => (
                <div key={e.inscription_id} className="bilan-fiche">
                  <div className="h">{e.nom}<span className="droite small text-muted">{e.moyenne === null ? '—' : fr(e.moyenne)}</span></div>
                  {(e.absences_non_justifiees > 0 || e.exclusions > 0) && (
                    <div className="small text-muted mb-1">{e.absences_non_justifiees} h d'absence non justifiée{e.exclusions ? ` · ${e.exclusions} exclusion(s)` : ''}</div>
                  )}
                  <div className="d-flex gap-2">
                    <div className="flex-fill"><div className="small text-muted">Travail</div>{choix(e, 'travail')}</div>
                    <div className="flex-fill"><div className="small text-muted">Conduite</div>{choix(e, 'conduite')}</div>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="table-responsive">
              <table className="bilan-grille">
                <thead>
                  <tr><th className="col1">Élève</th><th>Moyenne</th><th>Abs. non just.</th><th>Exclusions</th><th>Travail</th><th>Conduite</th></tr>
                </thead>
                <tbody>
                  {data.eleves.map((e) => (
                    <tr key={e.inscription_id}>
                      <td className="col1"><span className="text-muted me-2">{e.numero}</span>{e.nom}</td>
                      <td>{e.moyenne === null ? '—' : fr(e.moyenne)}</td>
                      <td>{e.absences_non_justifiees || '—'}</td>
                      <td>{e.exclusions || '—'}</td>
                      <td>
                        <div className="d-flex align-items-center gap-2">
                          {choix(e, 'travail')}
                          {e.travail_propose && !e.valide && <span className={`badge ${BADGE[e.travail_propose]}`}>proposé</span>}
                        </div>
                      </td>
                      <td>{choix(e, 'conduite')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </>
  );
}
