"""Document Word (.docx) du bilan pédagogique trimestriel, en paysage :
  1. page de garde (en-tête bilingue de l'établissement) ;
  2. I.1 Évaluations : tableau, légende, commentaire, graphique de réussite ;
  3. I.2 Fiche de synthèse de suivi pédagogique ;
  4. Analyse des données et avis du chef d'établissement (cadre laissé vide
     s'il n'a pas été rédigé dans l'application), signatures.
Le document reste modifiable dans Word."""
import io
from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from services.bilan_services import fr

VIOLET = 'E7E7FF'
GRIS = 'F2F2F2'
FONCE = 'D9DAFF'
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
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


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
    lignes = sum(len(n["lignes"]) + 1 for n in ev["niveaux"]) + 1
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
        _ligne_eval(t.rows[i], n["total"], fond=VIOLET, gras=True)
        i += 1
    _ligne_eval(t.rows[i], ev["total"], fond=FONCE, gras=True)

    largeurs = [Cm(2.6)] + [Cm(0.85)] * 12 + [Cm(1.15)] * 3 + [Cm(1.15)] * 3 + [Cm(0.9)] * 4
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
    _paragraphe(doc, f"I.1  ÉVALUATIONS DU {trimestre['libelle'].upper()}", gras=True, taille=11, souligne=True)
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
        doc.add_paragraph().add_run().add_picture(image, width=Cm(24))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    _paragraphe(doc, f"{_lieu(etab)}, le {_date_longue(date.today())}", italique=True, taille=10, align='right', apres=0)
    _paragraphe(doc, "Le Chef d'établissement", italique=True, taille=10, align='right')


# ---------------------------------------------------------------------------
# I.2 Synthèse
# ---------------------------------------------------------------------------

COLONNES_SYNTH = 17


def _ligne_synth(row, l, fond=None, gras=False):
    valeurs = [l["libelle"], _h(l["dues"]), _h(l["faites"]),
               _n(l["prevus"]["lecons"]), _n(l["faits"]["lecons"]),
               _n(l["prevus"]["lecons_digitalisees"]), _n(l["faits"]["lecons_digitalisees"]),
               _n(l["prevus"]["tp"]), _n(l["faits"]["tp"]),
               _n(l["prevus"]["tp_digitalises"]), _n(l["faits"]["tp_digitalises"]),
               '-' if l["composes"] is None else _n(l["composes"]),
               '-' if l["reussis"] is None else _n(l["reussis"]),
               '-' if l["taux_reussite"] is None else fr(l["taux_reussite"]),
               _n(l["enseignants"]), _h(l["absences"]),
               '—' if l["presence"] is None else fr(l["presence"], 1)]
    for i, v in enumerate(valeurs):
        _ecrire(row.cells[i], v, gras=gras, align='left' if i == 0 else 'center')
        if fond:
            _ombrer(row.cells[i], fond)


def _synthese(doc, data):
    syn, trimestre, etab = data["synthese"], data["trimestre"], data["etablissement"]
    _paragraphe(doc, "I.2  FICHE DE SYNTHÈSE DE SUIVI PÉDAGOGIQUE", gras=True, taille=11, align='center', souligne=True)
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
    groupes = [(1, 2, "Couverture des heures", ["Heures dues", "Heures faites"]),
               (3, 6, "Couverture des programmes", ["Leçons prévues", "Leçons faites", "Digit. prévues", "Digit. faites"]),
               (7, 10, "Réalisation des TP", ["TP prévus", "TP faits", "Digit. prévus", "Digit. faits"]),
               (11, 13, "Réussite des élèves", ["Élèves ayant composé", "Moy ≥ 10/20", "% de réussite"]),
               (14, 16, "Assiduité des enseignants", ["Effectif des enseignants", "Heures d'absence", "% de présence"])]
    for debut, fin, titre, sous in groupes:
        _ecrire(t.cell(0, debut).merge(t.cell(0, fin)), titre, gras=True)
        for k, s in enumerate(sous):
            _ecrire(t.cell(1, debut + k), s, gras=True, taille=7)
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
    largeurs = [Cm(4.2)] + [Cm(1.35)] * 16
    for j, w in enumerate(largeurs):
        for cell in t.columns[j].cells:
            cell.width = w
    _paragraphe(doc, f"Heures dues : sur l'année, d'après l'emploi du temps. Heures faites : heures programmées "
                     f"jusqu'à la fin du trimestre, moins les heures d'absence signalées. À cette date, on attend "
                     f"environ {fr(syn['attendu'], 0)} % de l'année.", taille=7.5, italique=True, apres=0)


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
    _ecrire(t.cell(0, 0), "Analyse des données par le chargé de la pédagogie", gras=True, taille=10)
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


def generer_docx(data, logo_path=None):
    doc = Document()
    section = doc.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = Cm(29.7), Cm(21)
    for marge in ('left_margin', 'right_margin'):
        setattr(section, marge, Cm(1.5))
    section.top_margin = section.bottom_margin = Cm(1.3)
    style = doc.styles['Normal']
    style.font.name = 'Calibri'
    style.font.size = Pt(10)
    style.font.color.rgb = RGBColor(0, 0, 0)

    _garde(doc, data, logo_path)
    _saut_de_page(doc)
    _evaluations(doc, data)
    _saut_de_page(doc)
    _synthese(doc, data)
    _saut_de_page(doc)
    _analyse_avis(doc, data)

    out = io.BytesIO()
    doc.save(out)
    out.seek(0)
    return out
