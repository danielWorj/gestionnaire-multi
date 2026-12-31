"""Document Word (.docx) du bilan pédagogique trimestriel, en paysage :
  1. page de garde (en-tête bilingue de l'établissement) ;
  2. I.1 Évaluations : tableau, légende, commentaire, graphique de réussite ;
  3. I.2 Fiche de synthèse de suivi pédagogique ;
  4. Analyse des données et avis du chef d'établissement (cadre laissé vide
     s'il n'a pas été rédigé dans l'application), signatures ;
Un sommaire suit la page de garde ; les pages sont numérotées.
Les fiches de suivi (Annexe n°01) sont un document à part (generer_fiches) : un
tableau par matière (une page chacune), un bandeau par spécialité suivi de ses
niveaux ; ou une fiche seule (generer_annexe).
Le document reste modifiable dans Word."""
import io
from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from services.bilan_services import fr
from services.fiche_suivi_services import agreger

VIOLET = 'E7E7FF'
GRIS = 'F2F2F2'
FONCE = 'D9DAFF'
BANDEAU = 'DCEAF7'   # ligne de spécialité dans les fiches regroupées
MOIS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre',
        'novembre', 'décembre']


def _date_longue(d):
    return f"{d.day:02d} {MOIS[d.month - 1]} {d.year}"


def _ombrer(cellule, couleur):
    tc_pr = cellule._tc.get_or_add_tcPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), couleur)
    tc_pr.append(shd)


def _ecrire(cellule, texte, gras=False, taille=7.5, align='center', italique=False):
    cellule.text = ''
    p = cellule.paragraphs[0]
    p.alignment = {'center': WD_ALIGN_PARAGRAPH.CENTER, 'left': WD_ALIGN_PARAGRAPH.LEFT,
                   'right': WD_ALIGN_PARAGRAPH.RIGHT, 'justify': WD_ALIGN_PARAGRAPH.JUSTIFY}[align]
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.space_before = Pt(0)
    run = p.add_run('' if texte is None else str(texte))
    run.bold = gras
    run.italic = italique
    run.font.size = Pt(taille)
    # Marque de paragraphe à la même taille : une case vide ne grandit pas la ligne.
    marque = OxmlElement('w:rPr')
    sz = OxmlElement('w:sz')
    sz.set(qn('w:val'), str(int(taille * 2)))
    marque.append(sz)
    p._p.get_or_add_pPr().append(marque)
    cellule.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    return p


def _entete_repetee(ligne):
    tr_pr = ligne._tr.get_or_add_trPr()
    el = OxmlElement('w:tblHeader')
    el.set(qn('w:val'), 'true')
    tr_pr.append(el)


def _sans_bordures(table):
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement('w:tblBorders')
    for bord in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
        el = OxmlElement(f'w:{bord}')
        el.set(qn('w:val'), 'nil')
        borders.append(el)
    tbl_pr.append(borders)


def _paragraphe(doc, texte='', gras=False, taille=10, align='left', italique=False, apres=4, souligne=False):
    p = doc.add_paragraph()
    p.alignment = {'center': WD_ALIGN_PARAGRAPH.CENTER, 'left': WD_ALIGN_PARAGRAPH.LEFT,
                   'right': WD_ALIGN_PARAGRAPH.RIGHT, 'justify': WD_ALIGN_PARAGRAPH.JUSTIFY}[align]
    p.paragraph_format.space_after = Pt(apres)
    p.paragraph_format.space_before = Pt(0)
    if texte:
        r = p.add_run(texte)
        r.bold, r.italic, r.underline = gras, italique, souligne
        r.font.size = Pt(taille)
    return p


def _saut_de_page(doc):
    # Accroché au dernier paragraphe s'il termine le document : un paragraphe vide dédié
    # déborderait sur une page blanche quand la page est pleine.
    dernier = doc.element.body[-2] if len(doc.element.body) > 1 else None  # [-1] = sectPr
    p = doc.paragraphs[-1] if dernier is not None and dernier.tag == qn('w:p') else doc.add_paragraph()
    p.add_run().add_break(WD_BREAK.PAGE)


def _n(v):
    return '' if v is None else f"{v:02d}" if isinstance(v, int) else str(v)


def _h(v):
    """Heures : entier si rond, une décimale sinon."""
    if v is None:
        return '—'
    return str(int(round(v))) if abs(v - round(v)) < 0.05 else fr(v, 1)


def _lieu(etab):
    return etab.get('adresse') or etab.get('region') or '................'


# ---------------------------------------------------------------------------
# Page de garde
# ---------------------------------------------------------------------------

def _entete(doc, etab, logo_path):
    t = doc.add_table(rows=1, cols=3)
    _sans_bordures(t)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    gauche = ["RÉPUBLIQUE DU CAMEROUN", "Paix-Travail-Patrie", "************",
              "MINISTÈRE DES ENSEIGNEMENTS SECONDAIRES"]
    droite = ["REPUBLIC OF CAMEROON", "Peace-Work-Fatherland", "************", "MINISTRY OF SECONDARY EDUCATION"]
    if etab.get('region'):
        gauche += ["************", f"DÉLÉGATION RÉGIONALE : {etab['region'].upper()}"]
        droite += ["************", f"REGIONAL DELEGATION: {etab['region'].upper()}"]
    gauche += ["************", (etab.get('nom') or '').upper()]
    droite += ["************", (etab.get('nom_bilingue') or etab.get('nom') or '').upper()]
    contact = ' '.join(x for x in [f"B.P. {etab['bp_numero']}" if etab.get('bp_numero') else '',
                                   f"Tél : {etab['telephone']}" if etab.get('telephone') else ''] if x)
    if contact:
        gauche.append(contact)
        droite.append(contact.replace('Tél', 'Tel').replace('B.P.', 'P.O. Box'))
    for i, lignes in ((0, gauche), (2, droite)):
        c = t.rows[0].cells[i]
        c.text = ''
        for j, texte in enumerate(lignes):
            p = c.paragraphs[0] if j == 0 else c.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_after = Pt(0)
            r = p.add_run(texte)
            r.bold = True
            r.font.size = Pt(8)
    c = t.rows[0].cells[1]
    c.text = ''
    c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    if logo_path and Path(logo_path).is_file():
        try:
            c.paragraphs[0].add_run().add_picture(str(logo_path), width=Cm(3.5))
        except Exception:  # image illisible : en-tête sans logo
            pass
    for i, largeur in enumerate((Cm(10.5), Cm(5.5), Cm(10.5))):
        t.columns[i].width = largeur
        for cell in t.columns[i].cells:
            cell.width = largeur


def _garde(doc, data, logo_path):
    etab, trimestre = data["etablissement"], data["trimestre"]
    _entete(doc, etab, logo_path)
    for _ in range(3):
        _paragraphe(doc)
    _paragraphe(doc, f"ANNÉE SCOLAIRE : {data['annee']['libelle'].replace('-', ' – ')}", gras=True, taille=20,
                align='center', apres=24)
    _paragraphe(doc, f"BILAN DES ACTIVITÉS PÉDAGOGIQUES DU {trimestre['libelle'].upper()}", gras=True, taille=22,
                align='center', apres=2)
    _paragraphe(doc, (etab.get('nom') or '').upper(), gras=True, taille=20, align='center', apres=14)
    _paragraphe(doc, f"(ÉVALUATIONS DU {trimestre['libelle'].upper()} ; TAUX DE COUVERTURE DES PROGRAMMES ET "
                     f"ASSIDUITÉ DES ENSEIGNANTS PAR MATIÈRE)", taille=11, align='center', apres=40)
    _paragraphe(doc, f"Fait à {_lieu(etab)}, le {_date_longue(date.today())}", italique=True, taille=12,
                align='right', apres=2)
    _paragraphe(doc, "Le Chef d'établissement", italique=True, taille=12, align='right')


# ---------------------------------------------------------------------------
# I.1 Évaluations
# ---------------------------------------------------------------------------

COLONNES_EVAL = 23


def _ligne_eval(row, l, fond=None, gras=False):
    valeurs = [l["libelle"]]
    for k in ('inscrits', 'presents', 'moyens', 'sous_moyens'):
        valeurs += [_n(l[k]['G']), _n(l[k]['F']), _n(l[k]['T'])]
    valeurs += [fr(l["taux"][s]) if l["taux"][s] is not None else '—' for s in ('G', 'F', 'T')]
    valeurs += [fr(l["moyenne"]), fr(l["pn"]), fr(l["dn"]), _n(l["bt"]), _n(l["avt"]), _n(l["bc"]), _n(l["avc"])]
    for i, v in enumerate(valeurs):
        _ecrire(row.cells[i], v, gras=gras or i in (3, 6, 9, 12, 15), align='left' if i == 0 else 'center')
        if fond:
            _ombrer(row.cells[i], fond)


def _tableau_evaluations(doc, ev):
    # Total de niveau seulement s'il regroupe plusieurs classes (sinon il répète la ligne de la classe).
    lignes = sum(len(n["lignes"]) + (1 if len(n["lignes"]) > 1 else 0) for n in ev["niveaux"]) + 1
    t = doc.add_table(rows=3 + lignes, cols=COLONNES_EVAL)
    t.style = 'Table Grid'
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    h0, h1, h2 = t.rows[0], t.rows[1], t.rows[2]
    for r in (h0, h1, h2):
        _entete_repetee(r)
    _ecrire(t.cell(0, 0).merge(t.cell(2, 0)), "CLASSE", gras=True)
    for col, titre in ((1, "INSCRITS"), (4, "PRÉSENTS")):
        _ecrire(t.cell(0, col).merge(t.cell(1, col + 2)), titre, gras=True)
    _ecrire(t.cell(0, 7).merge(t.cell(0, 12)), "NOMBRE DE", gras=True)
    _ecrire(t.cell(1, 7).merge(t.cell(1, 9)), "MOYENS", gras=True)
    _ecrire(t.cell(1, 10).merge(t.cell(1, 12)), "SOUS-MOYENS", gras=True)
    _ecrire(t.cell(0, 13).merge(t.cell(1, 15)), "% RÉUSSITE", gras=True)
    for col, titre in ((16, "MOY. GÉN."), (17, "P.N"), (18, "D.N")):
        _ecrire(t.cell(0, col).merge(t.cell(2, col)), titre, gras=True)
    _ecrire(t.cell(0, 19).merge(t.cell(1, 20)), "TRAVAIL", gras=True)
    _ecrire(t.cell(0, 21).merge(t.cell(1, 22)), "DISCIPLINE", gras=True)
    for i in range(5):
        for j, s in enumerate('GFT'):
            _ecrire(h2.cells[1 + i * 3 + j], s, gras=True)
    for col, s in ((19, "B.T"), (20, "AV.T"), (21, "B.C"), (22, "AV.C")):
        _ecrire(h2.cells[col], s, gras=True)
    for r in (h0, h1, h2):
        for c in r.cells:
            _ombrer(c, GRIS)

    i = 3
    for n in ev["niveaux"]:
        for l in n["lignes"]:
            _ligne_eval(t.rows[i], l)
            i += 1
        if len(n["lignes"]) > 1:
            _ligne_eval(t.rows[i], n["total"], fond=VIOLET, gras=True)
            i += 1
    _ligne_eval(t.rows[i], ev["total"], fond=FONCE, gras=True)

    largeurs = [Cm(3.1)] + [Cm(0.85)] * 12 + [Cm(1.15)] * 3 + [Cm(1.15)] * 3 + [Cm(1.1)] * 4
    for j, w in enumerate(largeurs):
        for cell in t.columns[j].cells:
            cell.width = w


def _graphique(ev):
    """PNG du taux de réussite par classe (barres), ou None."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None
    classes = [l for n in ev["niveaux"] for l in n["lignes"] if l["taux"]["T"] is not None]
    if not classes:
        return None
    largeur, hauteur = 2000, 560
    marge_g, marge_b, marge_h = 70, 90, 50
    img = Image.new('RGB', (largeur, hauteur), 'white')
    d = ImageDraw.Draw(img)
    police = petite = None
    # Police avec accents (la police par défaut de Pillow n'a ni « é » ni « — ») :
    # police à empattements comme le document (Times New Roman) : DejaVu Serif (image Docker,
    # fonts-dejavu-core), Times (Windows), à défaut une police sans empattements.
    for chemin in ('/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf', 'DejaVuSerif.ttf', 'C:/Windows/Fonts/times.ttf',
                   '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 'C:/Windows/Fonts/arial.ttf'):
        try:
            police, petite = ImageFont.truetype(chemin, 22), ImageFont.truetype(chemin, 18)
            break
        except OSError:
            continue
    if police is None:
        try:
            police = ImageFont.load_default(size=22)
            petite = ImageFont.load_default(size=18)
        except TypeError:
            police = petite = ImageFont.load_default()
    zone_h = hauteur - marge_b - marge_h
    for pct in (0, 25, 50, 75, 100):
        y = hauteur - marge_b - zone_h * pct / 100
        d.line([(marge_g, y), (largeur - 20, y)], fill=(225, 228, 234) if pct else (150, 150, 150), width=2)
        d.text((10, y - 11), f"{pct} %", fill=(120, 120, 120), font=petite)
    y50 = hauteur - marge_b - zone_h * 0.5
    for x in range(marge_g, largeur - 20, 24):
        d.line([(x, y50), (x + 12, y50)], fill=(255, 62, 29), width=3)
    pas = (largeur - marge_g - 40) / len(classes)
    barre = min(70, pas * 0.6)
    for k, l in enumerate(classes):
        taux = l["taux"]["T"]
        x = marge_g + 20 + k * pas + (pas - barre) / 2
        y = hauteur - marge_b - zone_h * min(taux, 100) / 100
        couleur = (113, 221, 55) if taux >= 50 else (255, 171, 0) if taux >= 35 else (255, 62, 29)
        d.rectangle([x, y, x + barre, hauteur - marge_b], fill=couleur)
        texte = fr(taux, 0)
        d.text((x + barre / 2 - d.textlength(texte, font=petite) / 2, y - 24), texte, fill=(56, 69, 81), font=petite)
        nom = l["libelle"][:12]
        d.text((x + barre / 2 - d.textlength(nom, font=petite) / 2, hauteur - marge_b + 12), nom,
               fill=(56, 69, 81), font=petite)
    d.text((marge_g, 8), "Taux de réussite par classe (%) — ligne rouge : 50 %", fill=(56, 69, 81), font=police)
    out = io.BytesIO()
    img.save(out, format='PNG')
    out.seek(0)
    return out


def _evaluations(doc, data):
    ev, trimestre, etab = data["evaluations"], data["trimestre"], data["etablissement"]
    p = _paragraphe(doc, f"I.1  ÉVALUATIONS DU {trimestre['libelle'].upper()}", gras=True, taille=11, souligne=True)
    _entree_sommaire(p, f"I.1  Évaluations du {trimestre['libelle'].lower()}")
    _tableau_evaluations(doc, ev)
    _paragraphe(doc, "G : Garçons ; F : Filles ; T : Total ; P.N : Plus forte moyenne ; D.N : Plus faible moyenne ; "
                     "B.T : Blâme travail ; AV.T : Avertissement travail ; B.C : Blâme conduite ; "
                     "AV.C : Avertissement conduite.", taille=7.5, apres=8)
    _paragraphe(doc, f"COMMENTAIRE DES RÉSULTATS DU {trimestre['libelle'].upper()} :", gras=True, taille=10,
                align='center', souligne=True, apres=4)
    p = _paragraphe(doc, data["commentaire"]["texte"], taille=10, align='justify', apres=8)
    p.paragraph_format.first_line_indent = Cm(1)
    image = _graphique(ev)
    if image:
        doc.add_paragraph().add_run().add_picture(image, width=Cm(21))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        doc.paragraphs[-1].paragraph_format.keep_with_next = True  # signature sur la même page que le graphique
    p = _paragraphe(doc, f"{_lieu(etab)}, le {_date_longue(date.today())}", italique=True, taille=10, align='right',
                    apres=0)
    p.paragraph_format.keep_with_next = True
    _paragraphe(doc, "Le Chef d'établissement", italique=True, taille=10, align='right')


# ---------------------------------------------------------------------------
# I.2 Synthèse
# ---------------------------------------------------------------------------

COLONNES_SYNTH = 17
GROUPES_SUIVI = [(1, 2, "Couverture des heures"), (3, 6, "Couverture des programmes"), (7, 10, "Réalisation des TP"),
                 (11, 13, "Réussite des élèves"), (14, 16, "Assiduité des enseignants")]


def _cellules_suivi(libelle, a, sans_tp=False):
    """Les 17 cases d'une ligne (fiche ou synthèse) : a = {valeurs, taux, composes, reussis}."""
    v, t = a["valeurs"], a["taux"]

    def tp(x):
        return '—' if x is None and sans_tp else _n(x)

    return [libelle, _h(v["heures_dues"]), _h(v["heures_faites"]),
            _n(v["lecons_prevues"]), _n(v["lecons_faites"]), _n(v["lecons_dig_prevues"]), _n(v["lecons_dig_faites"]),
            tp(v["tp_prevus"]), tp(v["tp_faits"]), tp(v["tp_dig_prevus"]), tp(v["tp_dig_faits"]),
            '-' if a["composes"] is None else _n(a["composes"]),
            '-' if a["reussis"] is None else _n(a["reussis"]),
            '-' if t["reussite"] is None else fr(t["reussite"]),
            _n(v["effectif"]), _n(v["en_poste"]),
            '—' if t["assiduite"] is None else fr(t["assiduite"], 1)]


def _ligne_synth(row, l, fond=None, gras=False, sans_tp=False, taille=7.5):
    cells = row.cells  # recalculé par python-docx à chaque accès : lu une seule fois
    for i, v in enumerate(_cellules_suivi(l["libelle"], l, sans_tp or l.get("sans_tp", False))):
        _ecrire(cells[i], v, gras=gras, align='left' if i == 0 else 'center', taille=taille)
        if fond:
            _ombrer(cells[i], fond)


def _largeurs(t, premiere=Cm(4.2), autres=Cm(1.35)):
    # Par ligne : t.columns[j].cells relit tout le tableau à chaque colonne.
    for r in t.rows:
        for j, cell in enumerate(r.cells):
            cell.width = premiere if j == 0 else autres


def _synthese(doc, data):
    syn, trimestre, etab = data["synthese"], data["trimestre"], data["etablissement"]
    p = _paragraphe(doc, "I.2  FICHE DE SYNTHÈSE DE SUIVI PÉDAGOGIQUE", gras=True, taille=11, align='center',
                    souligne=True)
    _entree_sommaire(p, "I.2  Fiche de synthèse de suivi pédagogique")
    _paragraphe(doc, f"ÉTABLISSEMENT : {(etab.get('nom') or '').upper()}        TRIMESTRE N° {trimestre['rang']:02d}"
                     f"        ANNÉE SCOLAIRE : {data['annee']['libelle'].replace('-', ' – ')}", gras=True, taille=10,
                align='center', apres=6)
    nb = sum(len(b["lignes"]) + (2 if syn["avec_filieres"] else 0) for b in syn["blocs"]) \
        + len(syn["regroupements"]) + 1
    t = doc.add_table(rows=2 + nb, cols=COLONNES_SYNTH)
    t.style = 'Table Grid'
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for r in (t.rows[0], t.rows[1]):
        _entete_repetee(r)
    _ecrire(t.cell(0, 0).merge(t.cell(1, 0)), "Discipline / Spécialité", gras=True)
    sous = ["Heures dues", "Heures faites", "Leçons prévues", "Leçons faites", "Digit. prévues", "Digit. faites",
            "TP prévus", "TP faits", "Digit. prévus", "Digit. faits", "Élèves ayant composé", "Moy ≥ 10/20",
            "% de réussite", "Effectif des enseignants", "Effectif en poste", "%"]
    for debut, fin, titre in GROUPES_SUIVI:
        _ecrire(t.cell(0, debut).merge(t.cell(0, fin)), titre, gras=True)
    for k, texte in enumerate(sous, 1):
        _ecrire(t.cell(1, k), texte, gras=True, taille=7)
    for r in (t.rows[0], t.rows[1]):
        for c in r.cells:
            _ombrer(c, GRIS)

    i = 2
    for b in syn["blocs"]:
        if syn["avec_filieres"]:
            cellule = t.cell(i, 0).merge(t.cell(i, COLONNES_SYNTH - 1))
            _ecrire(cellule, f"{b['code'] or ''} · {b['libelle']}".strip(' ·'), gras=True, align='left', taille=7)
            _ombrer(cellule, GRIS)
            i += 1
        for l in b["lignes"]:
            _ligne_synth(t.rows[i], l)
            i += 1
        if syn["avec_filieres"]:
            _ligne_synth(t.rows[i], b["total"], fond=VIOLET, gras=True)
            i += 1
    for r in syn["regroupements"]:
        _ligne_synth(t.rows[i], r, fond=VIOLET, gras=True)
        i += 1
    _ligne_synth(t.rows[i], syn["total"], fond=FONCE, gras=True)
    _largeurs(t)
    _paragraphe(doc, f"Totaux des fiches de suivi pédagogique. Heures dues : sur l'année. Leçons et TP "
                     f"faits : depuis la rentrée. À cette date, on attend environ {fr(syn['attendu'], 0)} % de l'année.",
                taille=7.5, italique=True, apres=0)


# ---------------------------------------------------------------------------
# Annexe : fiche de suivi pédagogique d'une matière dans une filière
# ---------------------------------------------------------------------------

def _annexe(doc, etab, fiche, annee, trimestre):
    _paragraphe(doc, f"FICHE DE SUIVI PÉDAGOGIQUE DU {trimestre['libelle'].upper()} DE L'ANNÉE SCOLAIRE "
                     f"{annee['libelle'].replace('-', ' – ')} (ANNEXE n°01)", gras=True, taille=12, align='center',
                souligne=True, apres=10)
    filiere = fiche["filiere"]
    for libelle, valeur in (("Établissement", (etab.get('nom') or '').upper()),
                            ("Spécialité / Série", (f"{filiere['libelle']} ({filiere['code']})"
                                                    if filiere and filiere['libelle'] != filiere['code']
                                                    else filiere['code']) if filiere else "—"),
                            ("Module / Discipline", fiche["matiere"]["libelle"])):
        p = _paragraphe(doc, taille=10.5, apres=2)
        r = p.add_run(f"{libelle} : ")
        r.bold = True
        r.font.size = Pt(10.5)
        p.add_run(valeur).font.size = Pt(10.5)
    _paragraphe(doc, apres=4)

    lignes = fiche["lignes"]
    t = doc.add_table(rows=3 + len(lignes) + 1, cols=COLONNES_SYNTH)
    t.style = 'Table Grid'
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for r in t.rows[:3]:
        _entete_repetee(r)
    _ecrire(t.cell(0, 0).merge(t.cell(2, 0)), "Classe", gras=True, taille=8)
    _ecrire(t.cell(0, 1).merge(t.cell(0, 2)), "Couverture des heures", gras=True, taille=8)
    _ecrire(t.cell(1, 1).merge(t.cell(2, 1)), "Heures dues", gras=True, taille=7.5)
    _ecrire(t.cell(1, 2).merge(t.cell(2, 2)), "Heures faites", gras=True, taille=7.5)
    _ecrire(t.cell(0, 3).merge(t.cell(0, 6)), "Couverture des programmes", gras=True, taille=8)
    _ecrire(t.cell(0, 7).merge(t.cell(0, 10)), "Réalisation des TP", gras=True, taille=8)
    for debut, titre in ((3, "Nombre de leçons"), (5, "Nombre de leçons digitalisées"), (7, "Nombre de TP"),
                         (9, "Nombre de TP digitalisés")):
        _ecrire(t.cell(1, debut).merge(t.cell(1, debut + 1)), titre, gras=True, taille=7.5)
        _ecrire(t.cell(2, debut), "Prévu", gras=True, taille=7.5)
        _ecrire(t.cell(2, debut + 1), "Fait", gras=True, taille=7.5)
    _ecrire(t.cell(0, 11).merge(t.cell(1, 13)), "Réussite des élèves", gras=True, taille=8)
    _ecrire(t.cell(0, 14).merge(t.cell(1, 16)), "Assiduité des enseignants", gras=True, taille=8)
    for k, texte in enumerate(("Ayant composé", "Moy ≥ 10/20", "% de réussite",
                               "Effectif des enseignants", "Effectif en poste", "%"), 11):
        _ecrire(t.cell(2, k), texte, gras=True, taille=7.5)
    for r in t.rows[:3]:
        for c in r.cells:
            _ombrer(c, GRIS)
    for i, l in enumerate(lignes, 3):
        # « 1ère année (ELEQ 1) » ; pas de parenthèse qui répète le libellé (« 6E (6e) »).
        redite = [c for c in l["classes"] if c.lower() != l["libelle"].lower()]
        libelle = f"{l['libelle']} ({', '.join(l['classes'])})" if redite else l["libelle"]
        _ligne_synth(t.rows[i], {**l, "libelle": libelle}, sans_tp=fiche["sans_tp"], taille=8.5)
    _ligne_synth(t.rows[3 + len(lignes)], {**fiche["total"], "libelle": "Total"}, fond=VIOLET, gras=True,
                 sans_tp=fiche["sans_tp"], taille=8.5)
    _largeurs(t, Cm(4.6), Cm(1.33))

    _paragraphe(doc, apres=10)
    _paragraphe(doc, f"Fait à {_lieu(etab)}, le {_date_longue(date.today())}.", italique=True, taille=10,
                align='right', apres=10)
    s = doc.add_table(rows=2, cols=2)
    _sans_bordures(s)
    _ecrire(s.cell(0, 0), "L'Animateur Pédagogique", italique=True, taille=11)
    _ecrire(s.cell(0, 1), "Le Chef d'établissement", italique=True, taille=11)
    _ecrire(s.cell(1, 0), "\n\n" + (fiche["animateur"]["nom"] if fiche.get("animateur") else ''), taille=10)


# ---------------------------------------------------------------------------
# Document des fiches de suivi : fiches regroupées par matière
# ---------------------------------------------------------------------------

def _garder_avec_suivante(ligne):
    for c in ligne.cells:
        for p in c.paragraphs:
            p.paragraph_format.keep_with_next = True


def _insecable(ligne):
    tr_pr = ligne._tr.get_or_add_trPr()
    el = OxmlElement('w:cantSplit')
    el.set(qn('w:val'), 'true')
    tr_pr.append(el)


def _entetes_matiere(t, premiere):
    lignes = list(t.rows)[:3]
    grille = [r.cells for r in lignes]  # t.cell() relit tout le tableau à chaque appel

    def case(i, j):
        return grille[i][j]

    for r in lignes:
        _entete_repetee(r)
    _ecrire(case(0, 0).merge(case(2, 0)), premiere, gras=True, taille=8)
    _ecrire(case(0, 1).merge(case(0, 2)), "Couverture des heures", gras=True, taille=8)
    _ecrire(case(1, 1).merge(case(2, 1)), "Heures dues", gras=True, taille=7.5)
    _ecrire(case(1, 2).merge(case(2, 2)), "Heures faites", gras=True, taille=7.5)
    _ecrire(case(0, 3).merge(case(0, 6)), "Couverture des programmes", gras=True, taille=8)
    _ecrire(case(0, 7).merge(case(0, 10)), "Réalisation des TP", gras=True, taille=8)
    for debut, titre in ((3, "Nombre de leçons"), (5, "Nombre de leçons digitalisées"), (7, "Nombre de TP"),
                         (9, "Nombre de TP digitalisés")):
        _ecrire(case(1, debut).merge(case(1, debut + 1)), titre, gras=True, taille=7.5)
        _ecrire(case(2, debut), "Prévu", gras=True, taille=7.5)
        _ecrire(case(2, debut + 1), "Fait", gras=True, taille=7.5)
    _ecrire(case(0, 11).merge(case(1, 13)), "Réussite des élèves", gras=True, taille=8)
    _ecrire(case(0, 14).merge(case(1, 16)), "Assiduité des enseignants", gras=True, taille=8)
    for k, texte in enumerate(("Ayant composé", "Moy ≥ 10/20", "% de réussite",
                               "Effectif des enseignants", "Effectif en poste", "%"), 11):
        _ecrire(case(2, k), texte, gras=True, taille=7.5)
    for r in lignes:
        for c in r.cells:
            _ombrer(c, GRIS)
        _insecable(r)               # en-tête jamais coupé…
        _garder_avec_suivante(r)    # …ni laissé seul en bas de page


def _nom_specialite(filiere):
    if filiere['libelle'] and filiere['libelle'] != filiere['code']:
        return f"{filiere['code']} · {filiere['libelle']}"
    return filiere['code'] or filiere['libelle'] or ''


LIGNES_TABLEAU_AERE = 30


def _tableau_matiere(doc, fiches):
    """Un tableau pour une matière : par spécialité, un bandeau coloré, ses
    niveaux puis son total (s'il y a plusieurs spécialités) ; total de la matière."""
    m = fiches[0]["matiere"]
    avec_filieres = any(f["filiere"] for f in fiches)
    plusieurs = len(fiches) > 1
    p = _paragraphe(doc, taille=11, apres=1)
    p.paragraph_format.keep_with_next = True
    for texte in ("MATIÈRE / DISCIPLINE : ", m["libelle"].upper()):
        r = p.add_run(texte)
        r.bold, r.font.size = True, Pt(11)
    anim = next((f["animateur"] for f in fiches if f.get("animateur")), None)
    p = _paragraphe(doc, f"Animateur pédagogique : {anim['nom'] if anim else '—'}", taille=9, italique=True, apres=3)
    p.paragraph_format.keep_with_next = True

    nb = sum((1 if f["filiere"] else 0) + len(f["lignes"]) + (1 if plusieurs else 0) for f in fiches) + 1
    # Beaucoup de spécialités : tableau resserré pour tenir sur une page.
    serre = nb > LIGNES_TABLEAU_AERE
    taille, hauteur_bandeau = (7.5, Cm(0.42)) if serre else (8.5, Cm(0.65))
    t = doc.add_table(rows=3 + nb, cols=COLONNES_SYNTH)
    t.style = 'Table Grid'
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    _entetes_matiere(t, "Spécialité / Classe" if avec_filieres else "Classe")
    i = 3
    for f in fiches:
        fil = f["filiere"]
        if fil:
            cases = t.rows[i].cells
            bandeau = cases[0].merge(cases[-1])
            _ecrire(bandeau, _nom_specialite(fil).upper(), gras=True, taille=8 if serre else 9)
            bandeau.paragraphs[0].runs[0].font.color.rgb = RGBColor(0x1F, 0x4E, 0x79)
            _ombrer(bandeau, BANDEAU)
            t.rows[i].height, t.rows[i].height_rule = hauteur_bandeau, WD_ROW_HEIGHT_RULE.AT_LEAST
            _garder_avec_suivante(t.rows[i])
            _insecable(t.rows[i])
            i += 1
        for k, l in enumerate(f["lignes"]):
            libelle = ' + '.join(l["classes"]) if l["classes"] else l["libelle"]
            _ligne_synth(t.rows[i], {**l, "libelle": libelle}, sans_tp=f["sans_tp"], taille=taille)
            _insecable(t.rows[i])
            if k == 0 and fil:
                _garder_avec_suivante(t.rows[i])  # le bandeau part avec au moins deux lignes
            i += 1
        if plusieurs:
            nom = (fil['code'] or fil['libelle']) if fil else 'sans spécialité'
            _ligne_synth(t.rows[i], {**f["total"], "libelle": f"Total {nom}"}, fond=VIOLET, gras=True,
                         sans_tp=f["sans_tp"], taille=taille)
            _insecable(t.rows[i])
            i += 1
    total = agreger([f["total"] for f in fiches])
    _ligne_synth(t.rows[i], {**total, "libelle": f"TOTAL {m['libelle'].upper()}"}, fond=FONCE, gras=True,
                 sans_tp=all(f["sans_tp"] for f in fiches), taille=taille)
    _insecable(t.rows[i])
    _largeurs(t, Cm(5.2), Cm(1.3))
    return t


def _fiches(doc, etab, annee, trimestre, fiches):
    """Annexe n°01 : matières générales puis professionnelles (ordre alphabétique),
    une page par matière ; signatures une seule fois, à la fin."""
    _paragraphe(doc, f"FICHES DE SUIVI PÉDAGOGIQUE DU {trimestre['libelle'].upper()} DE L'ANNÉE SCOLAIRE "
                     f"{annee['libelle'].replace('-', ' – ')} (ANNEXE n°01)", gras=True, taille=12,
                align='center', souligne=True, apres=4)
    _paragraphe(doc, f"Établissement : {(etab.get('nom') or '').upper()}", gras=True, taille=10.5, align='center',
                apres=10)
    par_matiere = {}
    for f in fiches:
        par_matiere.setdefault(f["matiere"]["id"], []).append(f)
    ordre = sorted(par_matiere.values(), key=lambda fs: (fs[0]["matiere"].get("type_enseignement") == 'professionnel',
                                                         (fs[0]["matiere"]["libelle"] or '').lower()))
    for k, fs in enumerate(ordre):
        if k:
            _saut_de_page(doc)
        t = _tableau_matiere(doc, fs)
    for r in t.rows[-3:]:  # signatures sur la même page que la fin du dernier tableau
        _garder_avec_suivante(r)
    p = _paragraphe(doc, apres=4)
    p.paragraph_format.keep_with_next = True
    p = _paragraphe(doc, f"Fait à {_lieu(etab)}, le {_date_longue(date.today())}.", italique=True, taille=10,
                    align='right', apres=10)
    p.paragraph_format.keep_with_next = True
    s = doc.add_table(rows=1, cols=2)
    _sans_bordures(s)
    _ecrire(s.cell(0, 0), "Les Animateurs Pédagogiques", italique=True, taille=11)
    _ecrire(s.cell(0, 1), "Le Chef d'établissement", italique=True, taille=11)


# ---------------------------------------------------------------------------
# Analyse et avis
# ---------------------------------------------------------------------------

def _puce(cellule, texte, symbole='➢', taille=10, retrait=0.6):
    p = cellule.add_paragraph()
    p.paragraph_format.left_indent = Cm(retrait)
    p.paragraph_format.first_line_indent = Cm(-0.5)
    p.paragraph_format.space_after = Pt(2)
    r = p.add_run(f"{symbole} {texte}")
    r.font.size = Pt(taille)
    return p


def _analyse_avis(doc, data):
    ana, avis, etab = data["analyse"], data["avis"], data["etablissement"]
    t = doc.add_table(rows=2, cols=2)
    t.style = 'Table Grid'
    _entree_sommaire(_ecrire(t.cell(0, 0), "Analyse des données par le chargé de la pédagogie", gras=True, taille=10),
                     "II.  Analyse des données et avis du chef d'établissement")
    _ecrire(t.cell(0, 1), "AVIS DU CHEF D'ÉTABLISSEMENT", gras=True, taille=10)
    gauche, droite = t.cell(1, 0), t.cell(1, 1)
    gauche.text = ''
    for k, ind in enumerate(ana["indicateurs"], 1):
        p = gauche.paragraphs[0] if k == 1 else gauche.add_paragraph()
        p.paragraph_format.space_after = Pt(6)
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        r = p.add_run(f"{k}- {ind['libelle']} : ")
        r.bold = True
        r.font.size = Pt(9.5)
        r = p.add_run(ind["texte"])
        r.font.size = Pt(9.5)
    if ana["vigilance"]:
        p = gauche.add_paragraph()
        r = p.add_run("Points de vigilance :")
        r.bold = True
        r.font.size = Pt(9.5)
        for v in ana["vigilance"]:
            _puce(gauche, v, '•', 9.5)

    droite.text = ''
    if avis["raisons"] or avis["mesures"]:
        p = droite.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.add_run(avis["intro"]).font.size = Pt(10)
        for k, r in enumerate(avis["raisons"]):
            _puce(droite, r + (',' if k < len(avis["raisons"]) - 1 else '.'))
        if avis["mesures"]:
            p = droite.add_paragraph()
            p.paragraph_format.space_before = Pt(8)
            r = p.add_run("Mesures envisagées :")
            r.bold = True
            r.font.size = Pt(10)
            for m in avis["mesures"]:
                _puce(droite, m)
    else:
        for _ in range(14):
            droite.add_paragraph()
    for cell in t.columns[0].cells:
        cell.width = Cm(13.3)
    for cell in t.columns[1].cells:
        cell.width = Cm(13.3)

    _paragraphe(doc, apres=6)
    _paragraphe(doc, f"Fait à {_lieu(etab)}, le {_date_longue(date.today())}.", gras=True, taille=10, align='right',
                apres=10)
    s = doc.add_table(rows=1, cols=2)
    _sans_bordures(s)
    _ecrire(s.cell(0, 0), "Le Censeur", italique=True, taille=11)
    _ecrire(s.cell(0, 1), "Le Chef d'établissement", italique=True, taille=11)


def _document():
    doc = Document()
    section = doc.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = Cm(29.7), Cm(21)
    for marge in ('left_margin', 'right_margin'):
        setattr(section, marge, Cm(1.5))
    section.top_margin = section.bottom_margin = Cm(1.3)
    style = doc.styles['Normal']
    style.font.name = POLICE
    polices = style.element.get_or_add_rPr().get_or_add_rFonts()
    for attr in ('w:ascii', 'w:hAnsi', 'w:cs', 'w:eastAsia'):
        polices.set(qn(attr), POLICE)
    style.font.size = Pt(10)
    style.font.color.rgb = RGBColor(0, 0, 0)
    # Numéro de page en pied de page, sauf sur la page de garde.
    section.different_first_page_header_footer = True
    p = section.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run("Page ").font.size = Pt(9)
    _champ(p, 'PAGE', '1', taille=9)
    p.add_run(" / ").font.size = Pt(9)
    _champ(p, 'NUMPAGES', '1', taille=9)
    # Word met à jour le sommaire et les numéros à l'ouverture du document.
    maj = OxmlElement('w:updateFields')
    maj.set(qn('w:val'), 'true')
    doc.settings.element.append(maj)
    return doc


POLICE = 'Times New Roman'


def _champ(p, instruction, provisoire='', taille=None):
    """Champ Word (PAGE, NUMPAGES, TOC…) dans le paragraphe p."""
    def run(enfant=None, texte=None):
        r = p.add_run(texte)
        if taille:
            r.font.size = Pt(taille)
        if enfant is not None:
            r._r.append(enfant)
        return r

    def car(type_):
        el = OxmlElement('w:fldChar')
        el.set(qn('w:fldCharType'), type_)
        return el

    run(car('begin'))
    instr = OxmlElement('w:instrText')
    instr.set(qn('xml:space'), 'preserve')
    instr.text = f' {instruction} '
    run(instr)
    run(car('separate'))
    run(texte=provisoire)
    run(car('end'))


def _entree_sommaire(p, texte, niveau=1):
    """Entrée de sommaire invisible (champ TC) accrochée au paragraphe p."""
    _champ(p, f'TC "{texte.replace(chr(34), chr(39))}" \\l {niveau}')


def _sommaire(doc):
    _paragraphe(doc, "SOMMAIRE", gras=True, taille=16, align='center', apres=18)
    p = _paragraphe(doc, taille=12)
    _champ(p, 'TOC \\f \\l "1-2" \\h \\z', "Ouvrez le document dans Word pour afficher le sommaire.", taille=12)


def _enregistrer(doc):
    out = io.BytesIO()
    doc.save(out)
    out.seek(0)
    return out


def generer_docx(data, logo_path=None):
    doc = _document()
    _garde(doc, data, logo_path)
    _saut_de_page(doc)
    _sommaire(doc)
    _saut_de_page(doc)
    _evaluations(doc, data)
    _saut_de_page(doc)
    _synthese(doc, data)
    _saut_de_page(doc)
    _analyse_avis(doc, data)
    return _enregistrer(doc)


def generer_fiches(etab, annee, trimestre, fiches):
    """Toutes les fiches de suivi du trimestre, regroupées par matière (sans le bilan)."""
    doc = _document()
    doc.sections[0].different_first_page_header_footer = False  # pas de page de garde
    _fiches(doc, etab, annee, trimestre, fiches)
    return _enregistrer(doc)


def generer_annexe(etab, fiche, logo_path=None):
    """Une fiche de suivi seule (téléchargée depuis la fiche)."""
    doc = _document()
    _annexe(doc, etab, fiche, fiche["annee"], fiche["trimestre"])
    return _enregistrer(doc)
