import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../lib/api';
import { useAuth } from '../context/AuthContext';
import { PageHeader, useToast } from '../components/ui';
import Select from '../components/Select';
import Modal from '../components/Modal';
import GrilleDefilante from '../components/GrilleDefilante';
import { SkelListe } from '../components/Skeleton';
import {
  BADGE_ETAT, FOND_ETAT, TEXTE_ETAT, etatReussite, fr, heures, telechargerBlob, useEstMobile,
} from '../lib/bilan';
import './bilan.css';

// Bilan pédagogique trimestriel (cf. server/services/bilan_services.py).
// Écran de VÉRIFICATION : chacun saisit dans son espace (progressions des
// enseignants, absences des enseignants, sanctions du conseil de classe) ;
// ici on relit, on corrige au besoin (heures dues, textes) et on génère le
// Word. Les trois blocs sont fermés à l'ouverture ; leur en-tête résume
// l'essentiel. Sur téléphone, les grilles deviennent des fiches.

const ICONES_ETAT = { ok: 'bxs-check-circle', warn: 'bxs-error-circle', todo: 'bx-radio-circle', info: 'bx-info-circle' };

function Bloc({ titre, resume, ouvert, onBasculer, children }) {
  return (
    <div className={`bilan-acc${ouvert ? ' ouvert' : ''}`}>
      <button type="button" className="bilan-acc-tete" onClick={onBasculer} aria-expanded={ouvert}>
        <i className="bx bx-chevron-right chev" />
        <span className="nom">{titre}</span>
        <span className="resume">{resume}</span>
      </button>
      {ouvert && <div className="bilan-acc-corps">{children}</div>}
    </div>
  );
}

function Taux({ valeur, etat, decimales = 0, suffixe = ' %' }) {
  if (valeur === null || valeur === undefined) return <span className="text-muted">—</span>;
  return <b className={TEXTE_ETAT[etat] || ''}>{fr(valeur, decimales)}{suffixe}</b>;
}

// ── Étapes ────────────────────────────────────────────────────────────────

function Etapes({ etapes, onRelancer, relance, onAvis, droitAvis }) {
  const pretes = etapes.filter((e) => e.etat === 'ok').length;
  return (
    <div className="card mb-3">
      <div className="card-header d-flex align-items-center gap-2 py-2">
        <i className="bx bx-list-check text-primary fs-4" />
        <span className="fw-semibold">Avant de générer</span>
        <span className={`badge ms-auto ${pretes === etapes.length ? 'bg-label-success' : 'bg-label-warning'}`}>{pretes} / {etapes.length} prêtes</span>
      </div>
      <div className="card-body py-3">
        <div className="bilan-etapes">
          {etapes.map((e) => (
            <div key={e.cle} className={`bilan-etape ${e.etat}`}>
              <div className="t"><i className={`bx ${ICONES_ETAT[e.etat] || 'bx-radio-circle'}`} />{e.libelle}</div>
              <div className="d">{e.detail}</div>
              {e.cle === 'progressions' && e.total > 0 && e.etat !== 'ok' && (
                <>
                  <div className="bilan-prog"><b style={{ width: `${Math.round((100 * e.fait) / e.total)}%` }} /></div>
                  <button type="button" className="btn btn-sm btn-label-primary" onClick={onRelancer} disabled={relance}>
                    {relance ? <span className="spinner-border spinner-border-sm me-1" /> : <i className="bx bx-bell me-1" />}
                    Relancer les {e.manquants.length}
                  </button>
                </>
              )}
              {e.cle === 'sanctions' && e.etat !== 'ok' && (
                <Link to="/conseil-de-classe" className="btn btn-sm btn-label-primary"><i className="bx bx-right-arrow-alt me-1" />Conseil de classe</Link>
              )}
              {e.cle === 'absences' && (
                <Link to="/absences-enseignants" className="btn btn-sm btn-label-secondary"><i className="bx bx-right-arrow-alt me-1" />Absences</Link>
              )}
              {e.cle === 'avis' && droitAvis && (
                <button type="button" className={`btn btn-sm ${e.etat === 'ok' ? 'btn-label-primary' : 'btn-primary'}`} onClick={onAvis}>
                  <i className="bx bx-edit me-1" />{e.etat === 'ok' ? 'Modifier' : 'Rédiger'}
                </button>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

// ── I.1 Évaluations ───────────────────────────────────────────────────────

function LigneEvaluation({ l, classe }) {
  const t = l.taux.T;
  return (
    <tr className={classe}>
      <td className="col1">{l.libelle}</td>
      {['inscrits', 'presents', 'moyens', 'sous_moyens'].map((k) => ['G', 'F', 'T'].map((s) => (
        <td key={k + s} className={s === 'T' ? 'num-fort' : ''}>{l[k][s]}</td>
      )))}
      <td>{fr(l.taux.G)}</td>
      <td>{fr(l.taux.F)}</td>
      <td><Taux valeur={t} etat={etatReussite(t)} decimales={2} suffixe="" /></td>
      <td className="num-fort">{fr(l.moyenne)}</td>
      <td>{fr(l.pn)}</td>
      <td>{fr(l.dn)}</td>
      <td>{l.bt}</td><td>{l.avt}</td><td>{l.bc}</td><td>{l.avc}</td>
    </tr>
  );
}

function TableEvaluations({ ev }) {
  return (
    <GrilleDefilante>
      <table className="bilan-grille">
        <thead>
          <tr>
            <th className="col1" rowSpan={3}>Classe</th>
            <th colSpan={3} rowSpan={2}>Inscrits</th>
            <th colSpan={3} rowSpan={2}>Présents</th>
            <th colSpan={6}>Nombre de</th>
            <th colSpan={3} rowSpan={2}>% réussite</th>
            <th rowSpan={3}>Moy. gén.</th>
            <th rowSpan={3}>P.N</th>
            <th rowSpan={3}>D.N</th>
            <th colSpan={2} rowSpan={2}>Travail</th>
            <th colSpan={2} rowSpan={2}>Conduite</th>
          </tr>
          <tr><th colSpan={3}>Moyens</th><th colSpan={3}>Sous-moyens</th></tr>
          <tr>
            {Array.from({ length: 5 }).flatMap((_, i) => ['G', 'F', 'T'].map((s) => <th key={`${i}${s}`}>{s}</th>))}
            <th>B.T</th><th>AV.T</th><th>B.C</th><th>AV.C</th>
          </tr>
        </thead>
        <tbody>
          {ev.niveaux.map((n) => [
            ...n.lignes.map((l) => <LigneEvaluation key={l.classe_id} l={l} />),
            <LigneEvaluation key={`t-${n.libelle}`} l={n.total} classe="sous" />,
          ])}
          <LigneEvaluation l={ev.total} classe="general" />
        </tbody>
      </table>
    </GrilleDefilante>
  );
}

function FichesEvaluations({ ev }) {
  return ev.niveaux.map((n) => (
    <div key={n.libelle}>
      {n.lignes.map((l) => {
        const t = l.taux.T;
        return (
          <div key={l.classe_id} className="bilan-fiche">
            <div className="h">{l.libelle}<span className={`badge droite ${BADGE_ETAT[etatReussite(t)]?.[0] || 'bg-label-secondary'}`}>{fr(t, 1)} %</span></div>
            <div className="small text-muted d-flex flex-wrap gap-2">
              <span>{l.inscrits.T} inscrits</span><span>{l.moyens.T} moyens / {l.presents.T}</span>
              <span>moy. <b className="text-body">{fr(l.moyenne)}</b></span><span>P.N {fr(l.pn)}</span><span>D.N {fr(l.dn)}</span>
            </div>
            {(l.bt + l.avt + l.bc + l.avc) > 0 && (
              <div className="small text-muted mt-1">Sanctions : B.T {l.bt} · AV.T {l.avt} · B.C {l.bc} · AV.C {l.avc}</div>
            )}
          </div>
        );
      })}
      <div className="bilan-fiche total">
        <div className="h">{n.total.libelle}<span className="badge droite bg-label-primary">{fr(n.total.taux.T, 1)} %</span></div>
        <div className="small text-muted">moy. {fr(n.total.moyenne)} · {n.total.moyens.T} moyens sur {n.total.presents.T}</div>
      </div>
    </div>
  ));
}

function Commentaire({ commentaire, onStyle, onTexte }) {
  const [texte, setTexte] = useState(commentaire.texte);
  useEffect(() => { setTexte(commentaire.texte); }, [commentaire.texte]);
  return (
    <div className="bilan-comm">
      <div className="bilan-comm-tete">
        <b>Commentaire des résultats</b>
        <span className="small text-muted">Style</span>
        <div className="bilan-seg" role="group" aria-label="Style">
          {[['courant', 'Courant'], ['soutenu', 'Soutenu']].map(([v, l]) => (
            <button key={v} type="button" className={commentaire.style === v ? 'on' : ''} onClick={() => onStyle({ style: v, formule: commentaire.formule })}>{l}</button>
          ))}
        </div>
        <span className="small text-muted">Formulation</span>
        <div className="bilan-seg" role="group" aria-label="Formulation">
          {[0, 1].map((f) => (
            <button key={f} type="button" className={commentaire.formule === f ? 'on' : ''} onClick={() => onStyle({ style: commentaire.style, formule: f })}>{f + 1}</button>
          ))}
        </div>
        {commentaire.retouche ? (
          <button type="button" className="btn btn-sm btn-link ms-auto p-0" onClick={() => onTexte(null)}><i className="bx bx-undo me-1" />Revenir au texte généré</button>
        ) : (
          <span className="small text-muted ms-auto"><i className="bx bx-pencil me-1" />Cliquez dans le texte pour le retoucher</span>
        )}
      </div>
      <textarea
        value={texte}
        onChange={(e) => setTexte(e.target.value)}
        onBlur={() => { if (texte.trim() !== commentaire.texte.trim()) onTexte(texte); }}
        aria-label="Commentaire des résultats"
      />
    </div>
  );
}

function Evaluations({ ev, commentaire, mobile, onStyle, onTexte }) {
  const r = ev.resume;
  const ecart = r.taux_filles !== null && r.taux_garcons !== null ? r.taux_filles - r.taux_garcons : null;
  const kpis = [
    ['Inscrits / présents', `${r.inscrits} / ${r.presents}`, `${r.inscrits - r.presents} sans moyenne`],
    ['Taux de réussite', `${fr(r.taux)} %`, `${r.moyens} élèves ont 10/20 ou plus`],
    ['Filles / garçons', `${fr(r.taux_filles, 1)} % / ${fr(r.taux_garcons, 1)} %`, ecart === null ? '' : `écart de ${fr(Math.abs(ecart), 1)} points`],
    ['Moyenne générale', `${fr(r.moyenne)}/20`, r.pn !== null ? `de ${fr(r.dn)} à ${fr(r.pn)}` : ''],
    r.precedent?.taux !== null && r.precedent?.taux !== undefined
      ? [`Par rapport au ${r.precedent.libelle}`, `${r.taux - r.precedent.taux >= 0 ? '+' : ''}${fr(r.taux - r.precedent.taux, 1)} pts`, `${fr(r.precedent.taux, 1)} % → ${fr(r.taux, 1)} %`]
      : ['Classes extrêmes', r.meilleure_classe ? `${r.meilleure_classe.classe} · ${r.moins_bonne_classe.classe}` : '—',
        r.meilleure_classe ? `${fr(r.meilleure_classe.taux, 1)} % · ${fr(r.moins_bonne_classe.taux, 1)} %` : ''],
  ];
  return (
    <>
      <div className="bilan-kpis">
        {kpis.map(([l, v, s]) => <div key={l} className="bilan-kpi"><div className="l">{l}</div><div className="v" title={v}>{v}</div><div className="s">{s}</div></div>)}
      </div>
      <p className="bilan-indice"><i className="bx bx-info-circle" />Chiffres calculés depuis les notes et le conseil de classe. Pour corriger une classe, passez par la saisie des notes ou le conseil de classe : ce tableau n'est pas modifiable.</p>
      {mobile ? <FichesEvaluations ev={ev} /> : <TableEvaluations ev={ev} />}
      {!mobile && (
        <div className="bilan-legende">G : garçons · F : filles · T : total · P.N : plus forte moyenne · D.N : plus faible moyenne · B.T / AV.T : blâme / avertissement travail · B.C / AV.C : blâme / avertissement conduite (décidés en conseil de classe ; travail proposé selon la moyenne tant que le conseil n'a pas validé).</div>
      )}
      <Commentaire commentaire={commentaire} onStyle={onStyle} onTexte={onTexte} />
    </>
  );
}

// ── I.2 Synthèse ──────────────────────────────────────────────────────────

function LigneSynthese({ l, classe, onDues }) {
  const corrigeable = Boolean(onDues);
  return (
    <tr className={classe}>
      <td className="col1">{l.libelle}</td>
      <td className={corrigeable ? 'bilan-cliquable' : ''} onClick={corrigeable ? () => onDues(l) : undefined} title={corrigeable ? 'Voir le calcul ou corriger' : undefined}>
        {l.correction ? <span className="bilan-corrige">{heures(l.dues)}</span>
          : corrigeable && l.sans_emploi_du_temps > 0 && !l.dues ? <span className="badge bg-label-warning">à saisir</span> : heures(l.dues)}
      </td>
      <td>{heures(l.faites)}</td>
      <td><Taux valeur={l.taux_heures} etat={l.etats.heures} /></td>
      <td>{l.prevus.lecons}</td><td>{l.faits.lecons}</td>
      <td><Taux valeur={l.taux_lecons} etat={l.etats.lecons} /></td>
      <td>{l.prevus.lecons_digitalisees}</td><td>{l.faits.lecons_digitalisees}</td>
      <td>{l.prevus.tp}</td><td>{l.faits.tp}</td>
      <td><Taux valeur={l.taux_tp} etat={l.etats.tp} /></td>
      <td>{l.prevus.tp_digitalises}</td><td>{l.faits.tp_digitalises}</td>
      <td>{l.composes ?? '—'}</td><td>{l.reussis ?? '—'}</td>
      <td><Taux valeur={l.taux_reussite} etat={l.etats.reussite} decimales={1} /></td>
      <td>{l.enseignants}</td>
      <td>{heures(l.absences)}</td>
      <td><Taux valeur={l.presence} etat={l.etats.presence} decimales={1} /></td>
    </tr>
  );
}

function TableSynthese({ syn, onDues }) {
  return (
    <GrilleDefilante hauteurMax="34rem">
      <table className="bilan-grille">
        <thead>
          <tr>
            <th className="col1" rowSpan={2}>Discipline / spécialité</th>
            <th colSpan={3}>Couverture des heures</th>
            <th colSpan={5}>Couverture des programmes (leçons)</th>
            <th colSpan={5}>Réalisation des TP</th>
            <th colSpan={3}>Réussite des élèves</th>
            <th colSpan={3}>Assiduité des enseignants</th>
          </tr>
          <tr>
            <th>Dues (année)</th><th>Faites</th><th>Taux</th>
            <th>Prévu</th><th>Fait</th><th>Taux</th><th>Digit. prévu</th><th>Digit. fait</th>
            <th>Prévu</th><th>Fait</th><th>Taux</th><th>Digit. prévu</th><th>Digit. fait</th>
            <th>Ont composé</th><th>Moy ≥ 10</th><th>%</th>
            <th>Enseignants</th><th>H. d'absence</th><th>% présence</th>
          </tr>
        </thead>
        <tbody>
          {syn.blocs.map((b) => [
            syn.avec_filieres && (
              <tr key={`g-${b.cle}`} className="groupe"><td className="col1">{b.code ? `${b.code} · ${b.libelle}` : b.libelle}</td><td colSpan={19} /></tr>
            ),
            ...b.lignes.map((l) => <LigneSynthese key={l.cle} l={l} onDues={onDues} />),
            syn.avec_filieres && <LigneSynthese key={`t-${b.cle}`} l={b.total} classe="sous" />,
          ])}
          {syn.regroupements.map((r) => <LigneSynthese key={r.cle} l={r} classe="regroupement" />)}
          <LigneSynthese l={syn.total} classe="general" />
        </tbody>
      </table>
    </GrilleDefilante>
  );
}

function BarreFiche({ nom, fait, total, attendu }) {
  if (!total) {
    return <div className="bilan-fl"><span className="n">{nom}</span><span className="text-muted">sans objet</span><span /><span /></div>;
  }
  const x = fait / total;
  const r = x / (attendu / 100);
  const etat = r >= 0.9 ? 'ok' : r >= 0.7 ? 'retard' : 'retard_important';
  return (
    <div className="bilan-fl">
      <span className="n">{nom}</span>
      <span className="b"><b style={{ width: `${Math.min(100, x * 100)}%`, background: FOND_ETAT[etat] }} /><i style={{ left: `${Math.min(100, attendu)}%` }} /></span>
      <span className="val">{heures(fait)}/{heures(total)}</span>
      <span className="pc">{Math.round(x * 100)}%</span>
    </div>
  );
}

function FicheSynthese({ l, attendu, total, onDues }) {
  return (
    <div className={`bilan-fiche${total ? ' total' : ''}`}>
      <div className="h">{l.libelle}{onDues && <button type="button" className="droite" onClick={() => onDues(l)} aria-label={`Corriger ${l.libelle}`}><i className="bx bx-edit-alt" /></button>}</div>
      <BarreFiche nom="Heures" fait={l.faites} total={l.dues} attendu={attendu} />
      <BarreFiche nom="Programme" fait={l.faits.lecons} total={l.prevus.lecons} attendu={attendu} />
      <BarreFiche nom="TP" fait={l.faits.tp} total={l.prevus.tp} attendu={attendu} />
      <div className="pied">
        {l.taux_reussite !== null && <span>Réussite <b>{fr(l.taux_reussite, 1)} %</b></span>}
        <span>Présence <b>{fr(l.presence, 1)} %</b></span>
        {l.correction && <span className="bilan-corrige ms-auto">h. dues corrigées</span>}
      </div>
    </div>
  );
}

function FichesSynthese({ syn, onDues }) {
  const [filtre, setFiltre] = useState('');
  const blocs = syn.blocs.filter((b) => !filtre || b.cle === filtre);
  return (
    <>
      {syn.blocs.length > 1 && (
        <div className="bilan-puces-f">
          <button type="button" className={!filtre ? 'on' : ''} onClick={() => setFiltre('')}>Toutes</button>
          {syn.blocs.map((b) => <button key={b.cle} type="button" className={filtre === b.cle ? 'on' : ''} onClick={() => setFiltre(b.cle)}>{b.code || b.libelle}</button>)}
        </div>
      )}
      {blocs.map((b) => (
        <div key={b.cle}>
          {b.lignes.map((l) => <FicheSynthese key={l.cle} l={l} attendu={syn.attendu} onDues={onDues} />)}
          {syn.avec_filieres && <FicheSynthese l={b.total} attendu={syn.attendu} total />}
        </div>
      ))}
      {!filtre && syn.regroupements.map((r) => <FicheSynthese key={r.cle} l={r} attendu={syn.attendu} total />)}
      {!filtre && <FicheSynthese l={syn.total} attendu={syn.attendu} total />}
    </>
  );
}

function HeuresDuesModal({ ligne, trimestreId, onClose, onSaved }) {
  const toast = useToast();
  const [valeur, setValeur] = useState(ligne.correction ? String(ligne.dues) : String(ligne.dues_calculees));
  const [motif, setMotif] = useState(ligne.correction?.motif || '');
  const [occupe, setOccupe] = useState(false);
  const envoyer = async (corps) => {
    setOccupe(true);
    try {
      await api.put(`/bilan/${trimestreId}/heures-dues`, { cle: ligne.cle, ...corps });
      onSaved(corps.valeur === null ? 'Heures dues : retour au calcul' : 'Heures dues corrigées');
    } catch (e) {
      toast(e.message, 'error');
      setOccupe(false);
    }
  };
  const nombre = Number(String(valeur).replace(',', '.'));
  return (
    <Modal
      title={<><i className="bx bx-time-five text-primary me-2" />Heures dues · {ligne.libelle}</>}
      size=""
      onClose={onClose}
      onSubmit={() => envoyer({ valeur: nombre, motif })}
      footer={(
        <>
          <button type="button" className="btn btn-outline-secondary" onClick={onClose}>Annuler</button>
          <button type="submit" className="btn btn-primary" disabled={occupe || Number.isNaN(nombre) || nombre < 0}>Enregistrer</button>
        </>
      )}
    >
      <label className="form-label">Calcul depuis l'emploi du temps</label>
      <div className="bilan-calc mb-3">
        <table>
          <tbody>
            <tr><td>Heures par semaine ({ligne.mc_ids.length} classe{ligne.mc_ids.length > 1 ? 's' : ''})</td><td>{heures(ligne.hebdo)} h</td></tr>
            <tr><td>Programmées jusqu'à la fin du trimestre</td><td>{heures(ligne.programmees)} h</td></tr>
            <tr className="tot"><td>Heures dues sur l'année (jours fériés déduits)</td><td>{heures(ligne.dues_calculees)} h</td></tr>
          </tbody>
        </table>
        {ligne.sans_emploi_du_temps > 0 && (
          <div className="text-warning small mt-1"><i className="bx bx-error me-1" />{ligne.sans_emploi_du_temps} classe(s) sans cours dans l'emploi du temps.</div>
        )}
      </div>
      <label className="form-label" htmlFor="dues-valeur">Valeur retenue pour le bilan</label>
      <div className="d-flex gap-2 align-items-center mb-3">
        <input id="dues-valeur" className="form-control" style={{ maxWidth: '8rem' }} inputMode="decimal" value={valeur} onChange={(e) => setValeur(e.target.value)} />
        <span>h</span>
        {ligne.correction && (
          <button type="button" className="btn btn-sm btn-outline-secondary ms-auto" disabled={occupe} onClick={() => envoyer({ valeur: null })}>
            <i className="bx bx-undo me-1" />Revenir au calcul ({heures(ligne.dues_calculees)} h)
          </button>
        )}
      </div>
      <label className="form-label" htmlFor="dues-motif">Motif de la correction</label>
      <input id="dues-motif" className="form-control" maxLength={255} value={motif} onChange={(e) => setMotif(e.target.value)} placeholder="Ex. : heures de rattrapage" />
      {ligne.correction && (
        <p className="small text-muted mt-2 mb-0"><i className="bx bx-history me-1" />Corrigé par {ligne.correction.par} le {ligne.correction.le}</p>
      )}
    </Modal>
  );
}

// ── Analyse ───────────────────────────────────────────────────────────────

function Indicateur({ ind, numero, onTexte }) {
  const [edition, setEdition] = useState(false);
  const [texte, setTexte] = useState(ind.texte);
  useEffect(() => { setTexte(ind.texte); }, [ind.texte]);
  const [classe, libelle] = BADGE_ETAT[ind.etat] || ['bg-label-secondary', 'Sans données'];
  const largeur = ind.valeur === null ? 0 : Math.min(100, ind.valeur);
  return (
    <div className="bilan-ind">
      <div className="h"><i className={`bx ${ind.icone} text-primary fs-5`} />{numero}. {ind.libelle}<span className={`badge ${classe}`}>{libelle}</span></div>
      <div className="bilan-jauge">
        <b style={{ width: `${largeur}%`, background: FOND_ETAT[ind.etat] || '#c9cdd4' }} />
        <i style={{ left: `${Math.min(100, ind.reference)}%` }} title="Attendu" />
      </div>
      <div className="bilan-jauge-l">
        <span>Réalisé : <b>{fr(ind.valeur, 1)} %</b></span>
        <span>{ind.reference === 100 ? 'Objectif : 100 %' : `Attendu à cette date : ${fr(ind.reference, 0)} %`}</span>
      </div>
      {edition ? (
        <div className="mt-2">
          <textarea className="form-control form-control-sm" rows={4} value={texte} onChange={(e) => setTexte(e.target.value)} />
          <div className="d-flex gap-2 mt-1 justify-content-end">
            <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => { setEdition(false); setTexte(ind.texte); }}>Annuler</button>
            <button type="button" className="btn btn-sm btn-primary" onClick={() => { onTexte(ind.cle, texte); setEdition(false); }}>Enregistrer</button>
          </div>
        </div>
      ) : (
        <p>
          {ind.texte}{' '}
          <button type="button" className="btn btn-link btn-sm p-0 align-baseline" onClick={() => setEdition(true)} aria-label="Retoucher le texte"><i className="bx bx-pencil" /></button>
          {ind.retouche && <button type="button" className="btn btn-link btn-sm p-0 ms-2 align-baseline" onClick={() => onTexte(ind.cle, null)}><i className="bx bx-undo" /> texte généré</button>}
        </p>
      )}
    </div>
  );
}

// ── Avis du chef d'établissement ──────────────────────────────────────────

function ListeSaisie({ valeurs, onChange, placeholder }) {
  const lignes = [...valeurs, ''];
  return lignes.map((v, i) => (
    // eslint-disable-next-line react/no-array-index-key
    <div key={i} className="bilan-raison">
      <span className="n">{i + 1}</span>
      <input
        className="form-control form-control-sm"
        value={v}
        maxLength={500}
        placeholder={placeholder}
        onChange={(e) => {
          const suivant = [...valeurs];
          if (i === valeurs.length) suivant.push(e.target.value); else suivant[i] = e.target.value;
          onChange(suivant);
        }}
      />
      {i < valeurs.length && (
        <button type="button" className="btn btn-sm btn-icon btn-text-secondary" aria-label="Supprimer" onClick={() => onChange(valeurs.filter((_, k) => k !== i))}><i className="bx bx-trash" /></button>
      )}
    </div>
  ));
}

function AvisModal({ avis, trimestreId, onClose, onSaved }) {
  const toast = useToast();
  const [intro, setIntro] = useState(avis.intro);
  const [raisons, setRaisons] = useState(avis.raisons);
  const [mesures, setMesures] = useState(avis.mesures);
  const [occupe, setOccupe] = useState(false);
  const suggestions = avis.suggestions.filter((s) => !raisons.some((r) => r.trim().toLowerCase() === s.toLowerCase()));
  const enregistrer = async () => {
    setOccupe(true);
    try {
      const corps = { intro: intro.trim() === avis.intro_generee ? null : intro, raisons: raisons.filter((r) => r.trim()), mesures: mesures.filter((m) => m.trim()) };
      await api.put(`/bilan/${trimestreId}/avis`, corps);
      onSaved(corps);
    } catch (e) {
      toast(e.message, 'error');
      setOccupe(false);
    }
  };
  return (
    <Modal
      title={<><i className="bx bx-message-square-edit text-primary me-2" />Avis du chef d'établissement</>}
      subtitle="Il apparaît dans le cadre de droite de la dernière page. Laissé vide, le cadre reste blanc pour l'écrire à la main."
      onClose={onClose}
      onSubmit={enregistrer}
      footer={(
        <>
          <button type="button" className="btn btn-outline-secondary" onClick={onClose}>Fermer</button>
          <button type="submit" className="btn btn-primary" disabled={occupe}>{occupe && <span className="spinner-border spinner-border-sm me-1" />}Enregistrer l'avis</button>
        </>
      )}
    >
      <label className="form-label" htmlFor="avis-intro">Phrase d'introduction</label>
      <div className="d-flex gap-2 align-items-start mb-3">
        <textarea id="avis-intro" className="form-control form-control-sm" rows={2} value={intro} onChange={(e) => setIntro(e.target.value)} />
        {intro !== avis.intro_generee && (
          <button type="button" className="btn btn-sm btn-outline-secondary flex-shrink-0" onClick={() => setIntro(avis.intro_generee)} title="Rétablir la phrase générée"><i className="bx bx-undo" /></button>
        )}
      </div>
      <label className="form-label">Raisons qui expliquent les résultats</label>
      <ListeSaisie valeurs={raisons} onChange={setRaisons} placeholder="Écrire une raison…" />
      {suggestions.length > 0 && (
        <>
          <label className="form-label mt-2">Suggestions (un clic pour ajouter)</label>
          <div className="bilan-puces mb-3">
            {suggestions.slice(0, 8).map((s) => <button key={s} type="button" className="bilan-puce" onClick={() => setRaisons([...raisons.filter((r) => r.trim()), s])}>+ {s}</button>)}
          </div>
        </>
      )}
      <label className="form-label mt-2">Mesures envisagées</label>
      <ListeSaisie valeurs={mesures} onChange={setMesures} placeholder="Écrire une mesure…" />
    </Modal>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────

export default function BilanPedagogiquePage() {
  const toast = useToast();
  const { activeEtablissementId } = useAuth();
  const mobile = useEstMobile();
  const [annees, setAnnees] = useState(null);
  const [annee, setAnnee] = useState('');
  const [trimestres, setTrimestres] = useState([]);
  const [trimestre, setTrimestre] = useState('');
  const [data, setData] = useState(null);
  const [erreur, setErreur] = useState('');
  const [chargement, setChargement] = useState(false);
  const [ouverts, setOuverts] = useState({});
  const [modale, setModale] = useState(null);
  const [occupe, setOccupe] = useState(null);
  const requeteRef = useRef('');

  useEffect(() => {
    api.get('/censeur/mon-espace').then((p) => {
      const liste = p.annees_scolaires || [];
      setAnnees(liste);
      setAnnee(String((liste.find((a) => a.active) || liste[0])?.id ?? ''));
    }).catch((e) => { setAnnees([]); toast(`Années scolaires : ${e.message}`, 'error'); });
  }, [toast, activeEtablissementId]);

  useEffect(() => {
    if (!annee) return;
    api.get(`/bilan/periodes?annee_scolaire_id=${annee}`).then((liste) => {
      setTrimestres(liste || []);
      // Par défaut : le dernier trimestre qui a des séquences.
      const avecSeq = (liste || []).filter((t) => t.nb_sequences > 0);
      setTrimestre((t) => ((liste || []).some((x) => String(x.id) === t) ? t : String((avecSeq[avecSeq.length - 1] || liste?.[0])?.id ?? '')));
    }).catch((e) => { setTrimestres([]); toast(`Trimestres : ${e.message}`, 'error'); });
  }, [annee, toast]);

  const requete = annee && trimestre ? `annee_scolaire_id=${annee}&trimestre_id=${trimestre}` : '';

  const charger = useCallback(async (silencieux = false) => {
    if (!requete) return;
    requeteRef.current = requete;
    if (!silencieux) setChargement(true);
    try {
      const d = await api.get(`/bilan/?${requete}`, { sansCopieLocale: true });
      if (requeteRef.current === requete) { setData(d); setErreur(''); }
    } catch (e) {
      if (requeteRef.current === requete) { setData(null); setErreur(e.message); }
    } finally {
      if (requeteRef.current === requete) setChargement(false);
    }
  }, [requete]);

  useEffect(() => { setData(null); charger(); }, [charger]);

  const basculer = (cle) => setOuverts((o) => ({ ...o, [cle]: !o[cle] }));

  const majCommentaire = async (corps) => {
    const precedent = data.commentaire;
    const variantes = precedent.variantes;
    const suivant = { ...precedent, ...corps };
    if ('style' in corps || 'formule' in corps) {
      suivant.texte = variantes[suivant.style][suivant.formule];
      suivant.retouche = false;
    } else if (corps.texte === null) {
      suivant.texte = variantes[precedent.style][precedent.formule];
      suivant.retouche = false;
    } else {
      suivant.retouche = true;
    }
    setData((d) => ({ ...d, commentaire: suivant }));
    try {
      await api.put(`/bilan/${trimestre}/commentaire`, 'texte' in corps ? corps : { ...corps, texte: null });
    } catch (e) {
      toast(e.message, 'error');
      setData((d) => ({ ...d, commentaire: precedent }));
    }
  };

  const majAnalyse = async (cle, texte) => {
    try {
      await api.put(`/bilan/${trimestre}/analyse`, { cle, texte });
      setData((d) => ({
        ...d,
        analyse: {
          ...d.analyse,
          indicateurs: d.analyse.indicateurs.map((i) => (i.cle === cle ? { ...i, texte: texte || i.texte_genere, retouche: Boolean(texte) } : i)),
        },
      }));
    } catch (e) {
      toast(e.message, 'error');
    }
  };

  const relancer = async () => {
    setOccupe('relance');
    try {
      const r = await api.post(`/bilan/${trimestre}/relancer`, { annee_scolaire_id: Number(annee) });
      toast(r.relances ? `${r.relances} enseignant${r.relances > 1 ? 's relancés' : ' relancé'}${r.sans_compte ? ` (${r.sans_compte} sans compte)` : ''}` : 'Déjà relancés aujourd\'hui', r.relances ? 'success' : 'info');
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setOccupe(null);
    }
  };

  const genererWord = async () => {
    setOccupe('word');
    try {
      const blob = await api.blob(`/bilan/docx?${requete}`);
      const t = trimestres.find((x) => String(x.id) === trimestre);
      const a = annees.find((x) => String(x.id) === annee);
      telechargerBlob(blob, `bilan_pedagogique_${(t?.libelle || '').replace(/\s+/g, '_')}_${a?.libelle || ''}.docx`);
    } catch (e) {
      toast(`Word : ${e.message}`, 'error');
    } finally {
      setOccupe(null);
    }
  };

  const resumes = useMemo(() => {
    if (!data) return {};
    const r = data.evaluations.resume;
    const t = data.synthese.total;
    const nbRetard = data.synthese.blocs.reduce((n, b) => n + b.lignes.filter((l) => l.etats.lecons === 'retard_important').length, 0);
    const inds = data.analyse.indicateurs;
    return {
      evaluations: (
        <>
          <span><b>{r.inscrits}</b> inscrits</span>
          <span><b>{fr(r.taux)} %</b> de réussite</span>
          <span>moy. gén. <b>{fr(r.moyenne)}</b></span>
          {r.taux_filles !== null && r.taux_garcons !== null && <span>filles <b>{fr(r.taux_filles, 1)} %</b> · garçons <b>{fr(r.taux_garcons, 1)} %</b></span>}
        </>
      ),
      synthese: (
        <>
          <span>heures <Taux valeur={t.taux_heures} etat={t.etats.heures} /></span>
          <span>programmes <Taux valeur={t.taux_lecons} etat={t.etats.lecons} /></span>
          <span>TP <Taux valeur={t.taux_tp} etat={t.etats.tp} /></span>
          <span>présence <Taux valeur={t.presence} etat={t.etats.presence} decimales={1} /></span>
          {nbRetard > 0 && <span className="text-warning"><i className="bx bxs-error-circle" /> <b className="text-warning">{nbRetard}</b> discipline{nbRetard > 1 ? 's' : ''} en retard</span>}
        </>
      ),
      analyse: (
        <>
          <span><b>{inds.length}</b> indicateurs</span>
          <span><b className="text-success">{inds.filter((i) => i.etat === 'ok').length}</b> dans les temps</span>
          <span><b className="text-danger">{inds.filter((i) => i.etat === 'retard_important').length}</b> à améliorer</span>
          {data.analyse.vigilance.length > 0 && <span><b>{data.analyse.vigilance.length}</b> point{data.analyse.vigilance.length > 1 ? 's' : ''} de vigilance</span>}
        </>
      ),
    };
  }, [data]);

  const boutonWord = (
    <button type="button" className="btn btn-primary" onClick={genererWord} disabled={!data || Boolean(occupe)}>
      {occupe === 'word' ? <span className="spinner-border spinner-border-sm me-1" /> : <i className="bx bxs-file-doc me-1" />}Générer le Word
    </button>
  );

  return (
    <>
      <PageHeader title="Bilan pédagogique" subtitle="Évaluations, couverture des programmes et assiduité des enseignants, par trimestre">
        <div className="bilan-entete-actions d-flex gap-2">
          <button type="button" className="btn btn-outline-secondary" onClick={() => charger()} disabled={!requete || chargement}><i className="bx bx-refresh me-1" />Recalculer</button>
          {boutonWord}
        </div>
      </PageHeader>

      <div className="card mb-3">
        <div className="card-body py-3 d-flex flex-wrap align-items-end gap-3">
          <div>
            <label className="form-label">Année scolaire</label>
            <Select className="form-select form-select-sm" style={{ minWidth: 150 }} value={annee} onChange={(e) => setAnnee(e.target.value)}>
              {annees === null ? <option>Chargement…</option> : annees.length ? annees.map((a) => <option key={a.id} value={a.id}>{a.libelle}{a.active ? ' (active)' : ''}</option>) : <option value="">Aucune année</option>}
            </Select>
          </div>
          <div>
            <label className="form-label">Trimestre</label>
            <Select className="form-select form-select-sm" style={{ minWidth: 180 }} value={trimestre} onChange={(e) => setTrimestre(e.target.value)}>
              {trimestres.length ? trimestres.map((t) => <option key={t.id} value={t.id}>{t.libelle}{t.nb_sequences ? '' : ' (sans séquence)'}</option>) : <option value="">Aucun trimestre</option>}
            </Select>
          </div>
          {data && <span className="small text-muted ms-auto">Calculé le {data.genere_le}</span>}
        </div>
      </div>

      {!requete ? (
        <div className="card"><div className="card-body text-center text-muted py-5"><i className="bx bx-info-circle me-1" />Choisissez une année et un trimestre.</div></div>
      ) : chargement && !data ? (
        <div className="card"><SkelListe lignes={8} label="Calcul du bilan…" className="px-3 py-2" /></div>
      ) : erreur ? (
        <div className="alert alert-warning">{erreur}</div>
      ) : data && (
        <>
          <Etapes etapes={data.etapes} onRelancer={relancer} relance={occupe === 'relance'} onAvis={() => setModale({ type: 'avis' })} droitAvis={data.droits?.avis} />
          {data.alertes.length > 0 && (
            <div className="alert alert-warning small">
              {data.alertes.map((a) => <div key={a}><i className="bx bx-error me-1" />{a}</div>)}
            </div>
          )}

          <Bloc titre="I.1 · Évaluations" resume={resumes.evaluations} ouvert={ouverts.evaluations} onBasculer={() => basculer('evaluations')}>
            <Evaluations ev={data.evaluations} commentaire={data.commentaire} mobile={mobile} onStyle={majCommentaire} onTexte={(texte) => majCommentaire({ texte })} />
          </Bloc>

          <Bloc titre="I.2 · Synthèse pédagogique" resume={resumes.synthese} ouvert={ouverts.synthese} onBasculer={() => basculer('synthese')}>
            <p className="bilan-indice"><i className="bx bx-info-circle" />Heures dues : calculées depuis l'emploi du temps ({mobile ? 'touchez ✎' : 'cliquez sur une valeur'} pour voir le calcul ou la corriger). Leçons et TP : saisis par les enseignants. Assiduité : absences signalées par le censeur ou le surveillant.</p>
            {mobile
              ? <FichesSynthese syn={data.synthese} onDues={(l) => setModale({ type: 'dues', ligne: l })} />
              : <TableSynthese syn={data.synthese} onDues={(l) => setModale({ type: 'dues', ligne: l })} />}
            <div className="bilan-legende">
              Attendu à cette date : <b>{fr(data.synthese.attendu, 0)} %</b> de l'année. Les taux sont en <span className="text-success fw-semibold">vert</span> dans les temps, <span className="text-warning fw-semibold">orange</span> en léger retard, <span className="text-danger fw-semibold">rouge</span> en retard important.
              {!data.synthese.avec_filieres && data.droits?.configuration && <> Pour des sous-totaux par filière (ESF, MACO…), configurez les filières dans <Link to="/configuration">Configuration</Link>.</>}
            </div>
          </Bloc>

          <Bloc titre="Analyse des données" resume={resumes.analyse} ouvert={ouverts.analyse} onBasculer={() => basculer('analyse')}>
            <p className="bilan-indice"><i className="bx bx-info-circle" />Texte généré à partir des chiffres, comparés à ce qui est attendu à cette date de l'année. Chaque paragraphe se retouche avec ✎.</p>
            <div className="bilan-ana">
              {data.analyse.indicateurs.map((ind, i) => <Indicateur key={ind.cle} ind={ind} numero={i + 1} onTexte={majAnalyse} />)}
            </div>
            {data.analyse.vigilance.length > 0 && (
              <div className="bilan-vigil">
                <div className="fw-semibold mb-1"><i className="bx bx-error text-warning me-1" />Points de vigilance (repérés automatiquement)</div>
                <ul>{data.analyse.vigilance.map((v) => <li key={v}>{v}</li>)}</ul>
              </div>
            )}
          </Bloc>

          <div className="bilan-fixe-mobile">{boutonWord}</div>
        </>
      )}

      {modale?.type === 'dues' && (
        <HeuresDuesModal
          ligne={modale.ligne}
          trimestreId={trimestre}
          onClose={() => setModale(null)}
          onSaved={(message) => { setModale(null); toast(message, 'success'); charger(true); }}
        />
      )}
      {modale?.type === 'avis' && data && (
        <AvisModal
          avis={data.avis}
          trimestreId={trimestre}
          onClose={() => setModale(null)}
          onSaved={(corps) => {
            setModale(null);
            toast('Avis enregistré', 'success');
            setData((d) => ({
              ...d,
              avis: { ...d.avis, intro: corps.intro || d.avis.intro_generee, raisons: corps.raisons, mesures: corps.mesures },
              etapes: d.etapes.map((e) => (e.cle === 'avis' ? { ...e, etat: corps.raisons.length || corps.intro ? 'ok' : 'todo', detail: corps.raisons.length ? `${corps.raisons.length} raison${corps.raisons.length > 1 ? 's' : ''} saisie${corps.raisons.length > 1 ? 's' : ''}` : 'Pas encore rédigé' } : e)),
            }));
          }}
        />
      )}
    </>
  );
}
