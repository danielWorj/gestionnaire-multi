import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api } from '../lib/api';
import { useAuth } from '../context/AuthContext';
import { PageHeader, useToast } from '../components/ui';
import { useGenerationDocument } from '../components/GenerationDocument';
import Select from '../components/Select';
import { SkelListe } from '../components/Skeleton';
import { etatFiche, lienFiche, nomFiliere, useEstMobile } from '../lib/bilan';
import './bilan.css';

// Fiches de suivi pédagogique (Annexe n°01 du bilan), cf.
// server/services/fiche_suivi_services.py : une fiche par matière et par
// filière, pour un trimestre. L'animateur pédagogique voit les matières qui
// lui sont confiées ; le censeur et le chef d'établissement voient tout,
// filtrent par animateur et relancent ceux qui n'ont pas fini.

function Tuile({ f, avecFilieres, trimestre }) {
  const [badge, texte, icone] = etatFiche(f);
  return (
    <Link to={lienFiche(f.matiere_id, f.filiere?.id, trimestre)} className="fs-tuile">
      <span className="t">{nomFiliere(f.filiere, avecFilieres)}</span>
      <span className="s" title={f.niveaux.join(', ')}>
        {f.nb_niveaux} niveau{f.nb_niveaux > 1 ? 'x' : ''} · {f.niveaux.join(', ')}
      </span>
      <span className={`badge ${badge}`}>{icone && <i className={`bx ${icone} me-1`} />}{texte}</span>
    </Link>
  );
}

export default function FichesSuiviPage() {
  const toast = useToast();
  const mobile = useEstMobile();
  const { generer, enCours, fenetre } = useGenerationDocument();
  const { activeEtablissementId } = useAuth();
  const [params, setParams] = useSearchParams();
  const [periodes, setPeriodes] = useState(null);
  const [annee, setAnnee] = useState('');
  const [data, setData] = useState(null);
  const [erreur, setErreur] = useState('');
  const [filtreAnim, setFiltreAnim] = useState('');
  const [aFinir, setAFinir] = useState(false);
  const [recherche, setRecherche] = useState('');
  const [ouverts, setOuverts] = useState({});
  const [relance, setRelance] = useState(false);
  const trimestre = params.get('trimestre') || '';

  useEffect(() => {
    api.get(`/fiches-suivi/trimestres${annee ? `?annee_scolaire_id=${annee}` : ''}`).then((p) => {
      setPeriodes(p);
      if (!annee && p.annee_id) setAnnee(String(p.annee_id));
      const valide = p.trimestres.some((t) => String(t.id) === trimestre);
      if (!valide && p.courant) setParams({ trimestre: String(p.courant) }, { replace: true });
      if (!p.trimestres.length) setErreur("Cette année scolaire n'a pas encore de trimestre.");
    }).catch((e) => setErreur(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [annee, activeEtablissementId]);

  useEffect(() => {
    if (!trimestre) return;
    setData(null);
    api.get(`/fiches-suivi/?trimestre_id=${trimestre}`)
      .then((d) => { setData(d); setErreur(''); })
      .catch((e) => setErreur(e.message));
  }, [trimestre, activeEtablissementId]);

  const animateurs = useMemo(() => {
    const vus = new Map();
    (data?.matieres || []).forEach((m) => { if (m.animateur) vus.set(m.animateur.id, m.animateur.nom); });
    return [...vus.entries()].sort((a, b) => a[1].localeCompare(b[1]));
  }, [data]);

  const matieres = useMemo(() => {
    const q = recherche.trim().toLowerCase();
    return (data?.matieres || []).filter((m) => (
      (!filtreAnim || (filtreAnim === 'aucun' ? !m.animateur : String(m.animateur?.id) === filtreAnim))
      && (!aFinir || m.completes < m.total)
      && (!q || m.matiere.libelle.toLowerCase().includes(q))
    ));
  }, [data, filtreAnim, aFinir, recherche]);

  const personnel = data?.droits?.personnel;
  const resume = data?.resume;
  const sansAnimateur = (data?.matieres || []).filter((m) => !m.animateur).length;

  const relancer = async () => {
    setRelance(true);
    try {
      const r = await api.post('/fiches-suivi/relancer', { trimestre_id: Number(trimestre) });
      const morceaux = [r.relances ? `${r.relances} animateur${r.relances > 1 ? 's' : ''} relancé${r.relances > 1 ? 's' : ''}` : 'Aucun animateur à relancer aujourd\'hui'];
      if (r.sans_compte) morceaux.push(`${r.sans_compte} sans compte de connexion`);
      if (r.sans_animateur) morceaux.push(`${r.sans_animateur} fiche${r.sans_animateur > 1 ? 's' : ''} sans animateur`);
      toast(morceaux.join(' · '), r.relances ? 'success' : 'info');
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setRelance(false);
    }
  };

  const telecharger = () => {
    const nom = `fiches_suivi_${data.trimestre.libelle}_${data.annee.libelle}`.replace(/[^\p{L}\p{N}-]+/gu, '_');
    generer({
      type: 'fiches',
      chemin: `/fiches-suivi/docx?trimestre_id=${trimestre}`,
      nom: `${nom}.docx`,
      detail: `${data.trimestre.libelle} · ${resume.total} fiche${resume.total > 1 ? 's' : ''}`,
    });
  };

  const titre = personnel ? 'Fiches de suivi pédagogique' : 'Mes fiches de suivi';
  return (
    <>
      {fenetre}
      <PageHeader title={titre} subtitle="Annexe n°01 : une fiche par matière et par filière, remplie à chaque trimestre">
        {resume && resume.total > 0 && (
          <span className={`badge fs-6 ${resume.completes === resume.total ? 'bg-label-success' : 'bg-label-warning'}`}>
            {resume.completes} / {resume.total} complète{resume.completes > 1 ? 's' : ''}
          </span>
        )}
        {resume && resume.total > 0 && (
          <button type="button" className="btn btn-primary" disabled={enCours} onClick={telecharger}>
            <i className="bx bxs-file-doc me-1" />{personnel ? 'Toutes les fiches (Word)' : 'Mes fiches (Word)'}
          </button>
        )}
      </PageHeader>

      <div className="card mb-3">
        <div className="card-body py-3 d-flex flex-wrap align-items-end gap-3">
          {periodes?.annees?.length > 1 && (
            <div>
              <label className="form-label">Année</label>
              <Select className="form-select form-select-sm" style={{ minWidth: 130 }} value={annee} onChange={(e) => setAnnee(e.target.value)}>
                {periodes.annees.map((a) => <option key={a.id} value={a.id}>{a.libelle}</option>)}
              </Select>
            </div>
          )}
          <div>
            <label className="form-label">Trimestre</label>
            <Select className="form-select form-select-sm" style={{ minWidth: 160 }} value={trimestre}
              onChange={(e) => setParams({ trimestre: e.target.value })}>
              {(periodes?.trimestres || []).map((t) => <option key={t.id} value={t.id}>{t.libelle}</option>)}
            </Select>
          </div>
          {personnel && (
            <div>
              <label className="form-label">Animateur</label>
              <Select className="form-select form-select-sm" style={{ minWidth: 200 }} value={filtreAnim} onChange={(e) => setFiltreAnim(e.target.value)}>
                <option value="">Tous les animateurs</option>
                {animateurs.map(([id, nom]) => <option key={id} value={id}>{nom}</option>)}
                {sansAnimateur > 0 && <option value="aucun">Sans animateur ({sansAnimateur})</option>}
              </Select>
            </div>
          )}
          {(data?.matieres?.length || 0) > 6 && (
            <div style={{ minWidth: 180 }}>
              <label className="form-label">Matière</label>
              <input type="search" className="form-control form-control-sm" placeholder="Rechercher…" value={recherche}
                onChange={(e) => setRecherche(e.target.value)} />
            </div>
          )}
          <div className="form-check mb-1">
            <input className="form-check-input" type="checkbox" id="fs-a-finir" checked={aFinir} onChange={(e) => setAFinir(e.target.checked)} />
            <label className="form-check-label small" htmlFor="fs-a-finir">À compléter seulement</label>
          </div>
          {data?.droits?.relancer && resume && resume.completes < resume.total && (
            <button type="button" className="btn btn-sm btn-outline-primary ms-auto" disabled={relance} onClick={relancer}>
              {relance ? <span className="spinner-border spinner-border-sm me-1" /> : <i className="bx bx-bell me-1" />}
              Relancer les animateurs
            </button>
          )}
        </div>
      </div>

      {erreur ? (
        <div className="card"><div className="card-body text-center py-5">
          <i className="bx bx-clipboard fs-1 text-muted d-block mb-2" />
          <div className="text-muted">{erreur}</div>
        </div></div>
      ) : !data ? (
        <div className="card"><SkelListe lignes={5} label="Chargement des fiches…" className="px-3 py-2" /></div>
      ) : !data.matieres.length ? (
        <div className="card"><div className="card-body text-center text-muted py-5">
          Aucune matière n'est enseignée dans des classes ayant des élèves cette année.
        </div></div>
      ) : !matieres.length ? (
        <div className="card"><div className="card-body text-center text-muted py-4">Aucune fiche ne correspond aux filtres.</div></div>
      ) : mobile ? (
        matieres.map((m) => {
          const ouvert = ouverts[m.matiere.id] ?? m.completes < m.total;
          return (
            <div key={m.matiere.id} className={`bilan-acc${ouvert ? ' ouvert' : ''}`}>
              <button type="button" className="bilan-acc-tete" aria-expanded={ouvert}
                onClick={() => setOuverts((o) => ({ ...o, [m.matiere.id]: !ouvert }))}>
                <i className="bx bx-chevron-right chev" />
                <span className="nom">{m.matiere.libelle}
                  <span className="d-block fs-anim">{m.completes} / {m.total} complète{m.completes > 1 ? 's' : ''}
                    {personnel && ` · ${m.animateur ? m.animateur.nom : 'sans animateur'}`}</span>
                </span>
              </button>
              {ouvert && (
                <div className="bilan-acc-corps">
                  {m.fiches.map((f) => {
                    const [badge, texte] = etatFiche(f);
                    return (
                      <Link key={f.cle} to={lienFiche(m.matiere.id, f.filiere?.id, trimestre)} className="bilan-fiche d-block text-reset">
                        <div className="h mb-0">{nomFiliere(f.filiere, data.avec_filieres)}
                          <span className={`badge droite ${badge}`}>{texte}</span>
                          <i className="bx bx-chevron-right text-muted" />
                        </div>
                        <div className="small text-muted">{f.niveaux.join(', ')}</div>
                      </Link>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })
      ) : (
        matieres.map((m) => (
          <div key={m.matiere.id} className="card mb-3">
            <div className="card-header py-2 d-flex align-items-center gap-2 flex-wrap">
              <b>{m.matiere.libelle}</b>
              {personnel && (
                <span className="fs-anim">
                  <i className="bx bx-user-pin me-1" />{m.animateur ? m.animateur.nom : 'Sans animateur'}
                </span>
              )}
              <span className={`badge ms-auto ${m.completes === m.total ? 'bg-label-success' : 'bg-label-secondary'}`}>
                {m.completes} / {m.total}
              </span>
            </div>
            <div className="card-body pt-0">
              <div className="fs-tuiles">
                {m.fiches.map((f) => (
                  <Tuile key={f.cle} f={{ ...f, matiere_id: m.matiere.id }} avecFilieres={data.avec_filieres} trimestre={trimestre} />
                ))}
              </div>
            </div>
          </div>
        ))
      )}

      {data && personnel && sansAnimateur > 0 && !filtreAnim && (
        <div className="alert alert-warning small d-flex gap-2 align-items-start">
          <i className="bx bx-error-circle fs-5" />
          <div>
            <b>{sansAnimateur} matière{sansAnimateur > 1 ? 's' : ''} sans animateur.</b> Leurs fiches restent remplissables par le censeur et le chef
            d'établissement ; on désigne les animateurs dans Configuration › Filières &amp; bilan.
          </div>
        </div>
      )}
    </>
  );
}
