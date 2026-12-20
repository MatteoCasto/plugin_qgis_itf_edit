# -*- coding: utf-8 -*-
"""ITF Edit : ouvre un ITF INTERLIS 1 avec son modèle (.ili) dans QGIS.

Organisation (pensée pour l'enseignement) :
  groupe « fichier »
    groupe par TOPIC (ordre du fichier)
      une couche par TABLE de l'ITF (ordre du fichier), nommée comme la table
        - table avec géométrie : couche points ou lignes ;
          une table à plusieurs géométries (ex. PosImmeuble : Pos + Ligne_auxiliaire)
          donne une couche « principale » (avec les attributs) et une couche
          « Table (Attribut) » par géométrie supplémentaire ;
        - table sans géométrie : couche sans géométrie.
  Champs : tid, un champ par attribut du modèle (énumérations en liste de
  valeurs), ligne_itf (n° de la ligne OBJE dans le fichier).
Enregistrement : seules les lignes modifiées sont réécrites, le reste est
recopié octet pour octet.
"""
import os
import uuid

from qgis.PyQt.QtCore import QVariant, QTimer, QSettings
from qgis.PyQt.QtGui import QIcon, QColor
from qgis.PyQt.QtWidgets import QAction, QFileDialog, QMessageBox, QInputDialog
from qgis.core import (
    Qgis, QgsProject, QgsVectorLayer, QgsFeature, QgsField, QgsGeometry,
    QgsPoint, QgsPointXY, QgsLineSymbol, QgsMarkerSymbol,
    QgsSingleSymbolRenderer, QgsCompoundCurve, QgsCircularString,
    QgsLineString, QgsMultiCurve, QgsRectangle, QgsEditorWidgetSetup,
)

from .itf_core import ItfDoc, check_nodes, check_dangles
from . import ili1

P_UID = 'itfedit/uid'
P_SRC = 'itfedit/source'
P_ILI = 'itfedit/ili'
P_KIND = 'itfedit/kind'      # 'point' | 'line' | 'table'
P_TABLE = 'itfedit/table'    # « topic<TAB>table »
P_GEOM = 'itfedit/geom'      # attribut géométrique de la couche ('' pour une table)
P_MAIN = 'itfedit/main'      # '1' : la couche porte les attributs de la table
EPSG = {'MN95': 'EPSG:2056', 'MN03': 'EPSG:21781', None: 'EPSG:2056'}
TITLE = 'ITF Edit'
UNDEF = '@'
F_TID, F_LINE, F_REC, F_GEO = 'tid', 'ligne_itf', '_rec', '_geo'
FIXED = (F_TID, F_LINE, F_REC, F_GEO)


def geom_to_parts(geom):
    """QgsGeometry (ligne/courbe) -> [('L'|'A', [(x, y), ...]), ...]"""
    if geom is None or geom.isEmpty():
        return None
    g = geom.constGet()
    if isinstance(g, QgsMultiCurve):
        if g.numGeometries() != 1:
            return None
        g = g.geometryN(0)
    if isinstance(g, QgsCompoundCurve):
        curves = [g.curveAt(i) for i in range(g.nCurves())]
    elif isinstance(g, (QgsLineString, QgsCircularString)):
        curves = [g]
    else:
        return None
    parts = []
    for c in curves:
        pts = [(p.x(), p.y()) for p in c.points()]
        if isinstance(c, QgsCircularString):
            if len(pts) < 3 or len(pts) % 2 == 0:
                return None
            parts.append(('A', pts))
        else:
            if len(pts) < 2:
                return None
            parts.append(('L', pts))
    return parts or None


def _null(v):
    return v is None or (hasattr(v, 'isNull') and v.isNull())


# ----------------------------------------------------------------------
# Symbologie : une couleur par topic
# ----------------------------------------------------------------------
# (préfixe du topic, couleur, épaisseur des lignes en mm)
TOPIC_STYLE = [
    ('Points_fixesCategorie1', '110,0,140', 0.26),   # PF : violets
    ('Points_fixesCategorie2', '150,40,190', 0.26),
    ('Points_fixesCategorie3', '200,60,200', 0.26),
    ('Couverture_du_sol', '0,150,60', 0.26),         # CS : vert
    ('Objets_divers', '0,140,150', 0.26),            # OD : turquoise
    ('Altimetrie', '150,95,40', 0.26),               # AL : brun
    ('Nomenclature', '110,110,110', 0.26),           # NO : gris
    ('Biens_fonds', '220,0,0', 0.40),                # BF : rouge, plus épais
    ('Conduites', '190,160,0', 0.26),                # CO : jaune foncé
    ('Limites_commune', '0,0,0', 0.50),              # limites : noir épais
    ('Limites_district', '0,0,0', 0.50),
    ('Limites_canton', '0,0,0', 0.50),
    ('Limites_nationale', '0,0,0', 0.50),
    ('Adresses_des_batiments', '0,90,220', 0.26),    # BAT : bleu
    ('Repartitions_plans', '170,170,170', 0.20),     # RP : gris clair
    ('Domaines_numerotation', '200,200,200', 0.20),
    ('NPA_Localite', '230,110,170', 0.26),           # rose
    ('Zones_glissement', '130,130,0', 0.26),         # olive
]
FALLBACK = ['60,60,60', '0,120,120', '120,60,0', '60,0,120', '0,80,0', '120,0,60']
SEL_COLOR = '255,140,0'      # orange


def _topic_style(topic):
    for pre, col, w in TOPIC_STYLE:
        if topic and topic.startswith(pre):
            return col, w
    h = sum(ord(c) for c in (topic or ''))
    return FALLBACK[h % len(FALLBACK)], 0.26


def _set_selection(lyr, sym):
    """Sélection orange épaisse (symbole de sélection propre à la couche)."""
    try:
        sp = lyr.selectionProperties()
        sp.setSelectionColor(QColor(255, 140, 0))
        sp.setSelectionSymbol(sym)
        sp.setSelectionRenderingMode(Qgis.SelectionRenderingMode.CustomSymbol)
    except Exception:  # noqa  (QGIS < 3.34 : couleur de sélection du projet)
        QgsProject.instance().setSelectionColor(QColor(255, 140, 0))


MAJ_DASH = '2;1'             # traitillé des mises à jour : tiret;espace en mm


def _is_maj(table):
    """Table de mise à jour (Mise_a_jourCS, MiseAJourBF…), dans tout topic."""
    return (table or '').replace('_', '').lower().startswith('miseajour')


def style_layer(lyr, topic, centroid, table=''):
    col, w = _topic_style(topic)
    if lyr.customProperty(P_KIND) == 'line':
        props = {'color': col, 'width': str(w)}
        if _is_maj(table):   # périmètres de mise à jour : même couleur, traitillé
            props.update({'capstyle': 'flat', 'use_custom_dash': '1',
                          'customdash': MAJ_DASH, 'customdash_unit': 'MM'})
        lyr.setRenderer(QgsSingleSymbolRenderer(QgsLineSymbol.createSimple(props)))
        _set_selection(lyr, QgsLineSymbol.createSimple({'color': SEL_COLOR, 'width': '1.2'}))
    elif lyr.customProperty(P_KIND) == 'point':
        if centroid:   # centroïde d'une AREA : croix
            props = {'name': 'cross', 'color': col, 'outline_color': col,
                     'size': '3', 'outline_width': '0.35'}
            sel = dict(props, color=SEL_COLOR, outline_color=SEL_COLOR, size='5',
                       outline_width='0.9')
        else:
            props = {'name': 'circle', 'color': col, 'size': '1.6',
                     'outline_color': '255,255,255', 'outline_width': '0.2'}
            sel = dict(props, color=SEL_COLOR, size='3', outline_color=SEL_COLOR)
        lyr.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple(props)))
        _set_selection(lyr, QgsMarkerSymbol.createSimple(sel))


# ----------------------------------------------------------------------
# Couches : création et remplissage
# ----------------------------------------------------------------------
def _key(lyr):
    v = lyr.customProperty(P_TABLE) or ''
    return tuple(v.split('\t', 1)) if '\t' in v else None


def _is_main(lyr):
    return lyr.customProperty(P_MAIN) == '1'


def _z_slots(lay):
    return [s for s in lay.coords() if s.n == 3]


def _slot_comment(s):
    """Info pédagogique affichée en infobulle de l'en-tête de colonne."""
    t = []
    if s.leaves:
        t.append('énumération : ' + ', '.join('%d=%s' % (i, v) for i, v in enumerate(s.leaves)))
    elif s.typetext:
        t.append(s.typetext)
    t.append('OPTIONAL' if s.optional else 'obligatoire')
    return ' — '.join(t)


def make_layer(kind, name, crs, lay, main):
    """kind : 'point' | 'line' | 'table'. Champs : tid, attributs (si main),
    ligne_itf, _rec (ligne OBJE, interne), _geo (n° de géométrie, interne)."""
    uri = {'point': 'Point?crs=%s' % crs, 'line': 'CompoundCurve?crs=%s' % crs,
           'table': 'None'}[kind]
    lyr = QgsVectorLayer(uri, name, 'memory')
    fields = [QgsField(F_TID, QVariant.String, 'string', 0, 0, 'TID de l\'objet')]
    if main:
        for s in lay.values():
            fields.append(QgsField(s.name, QVariant.String, 'string', 0, 0, _slot_comment(s)))
        for s in _z_slots(lay):
            fields.append(QgsField(s.name + '_z', QVariant.String, 'string', 0, 0,
                                   'altitude de %s (COORD3)' % s.name))
    fields += [QgsField(F_LINE, QVariant.Int, 'integer', 0, 0,
                        'n° de la ligne OBJE dans le fichier ITF'),
               QgsField(F_REC, QVariant.Int), QgsField(F_GEO, QVariant.Int)]
    lyr.dataProvider().addAttributes(fields)
    lyr.updateFields()
    cfg = lyr.editFormConfig()
    flds = lyr.fields()
    for i in range(flds.count()):
        cfg.setReadOnly(i, flds.at(i).name() in FIXED)
    lyr.setEditFormConfig(cfg)
    # énumérations : liste de valeurs (on voit le nom, l'ITF garde le code)
    if main:
        for s in lay.values():
            if s.leaves:
                vm = [{'%d – %s' % (i, v): str(i)} for i, v in enumerate(s.leaves)]
                if s.optional:
                    vm.insert(0, {'(non défini)': UNDEF})
                lyr.setEditorWidgetSetup(flds.indexFromName(s.name),
                                         QgsEditorWidgetSetup('ValueMap', {'map': vm}))
    for n in (F_REC, F_GEO):   # internes : cachés
        lyr.setEditorWidgetSetup(flds.indexFromName(n), QgsEditorWidgetSetup('Hidden', {}))
    # « Hidden » ne cache que dans le formulaire : cacher aussi les colonnes
    # dans la table attributaire
    tc = lyr.attributeTableConfig()
    tc.update(flds)
    cols = tc.columns()
    for c in cols:
        if c.name in (F_REC, F_GEO):
            c.hidden = True
    tc.setColumns(cols)
    lyr.setAttributeTableConfig(tc)
    return lyr


def index_doc(doc):
    recs, pts, blks = {}, {}, {}
    for li in sorted(doc.records):
        r = doc.records[li]
        recs.setdefault((r.topic, r.table), []).append(li)
    for p in doc.points:
        pts.setdefault(((p.topic, p.table), p.attr), []).append(p)
    for b in doc.blocks:
        blks.setdefault(((b.topic, b.table), b.attr), []).append(b)
    return recs, pts, blks


def _attr_values(doc, lay, li):
    """Valeurs des champs attributs (main) pour l'objet de la ligne OBJE li."""
    vals = doc.obje_values(li)
    ok = len(vals) == lay.ntok
    out = [vals[s.pos] if ok else None for s in lay.values()]
    out += [vals[s.pos + 2] if ok else None for s in _z_slots(lay)]
    return out


def fill_layer(lyr, doc, idx):
    recs, pts, blks = idx
    key = _key(lyr)
    lay = doc.layouts[key]
    kind = lyr.customProperty(P_KIND)
    geom = lyr.customProperty(P_GEOM)
    main = _is_main(lyr)
    lyr.dataProvider().truncate()
    feats = []

    def feat(li, geo_idx, g):
        f = QgsFeature(lyr.fields())
        if g is not None:
            f.setGeometry(g)
        a = [doc.records[li].tid]
        if main:
            a += _attr_values(doc, lay, li)
        f.setAttributes(a + [li + 1, li, geo_idx])
        feats.append(f)
    if kind == 'table':
        for li in recs.get(key, []):
            feat(li, -1, None)
    elif kind == 'point':
        for p in pts.get((key, geom), []):
            feat(p.line, p.idx, QgsGeometry(QgsPoint(p.x, p.y)))
    else:
        for b in blks.get((key, geom), []):
            feat(b.obje_line, b.idx, QgsGeometry.fromWkt(b.wkt()))
    lyr.dataProvider().addFeatures(feats)
    lyr.updateExtents()
    # Prévenir QGIS que les données ont changé : sinon l'index d'accrochage
    # de l'outil de sommets garde les anciens identifiants.
    lyr.reload()
    lyr.triggerRepaint()


def fill_layers(layers, doc):
    idx = index_doc(doc)
    for lyr in layers:
        if _key(lyr) in doc.layouts:
            fill_layer(lyr, doc, idx)


# ----------------------------------------------------------------------
# Résumé avant enregistrement
# ----------------------------------------------------------------------
def _fmt_pt(p, x, y):
    return '%.*f / %.*f' % (p.dx, x, p.dy, y)


def _label(slot, v):
    if slot is not None and slot.leaves and v.isdigit() and int(v) < len(slot.leaves):
        return '%s (%s)' % (v, slot.leaves[int(v)])
    return v


def build_summary(doc, nb, changed, npt, new_attrs, attr_err, direct, delete, errors):
    """-> (résumé court, détail complet) en texte."""
    short, det = [], []

    def count_by_table(items):
        c = {}
        for t in items:
            c[t] = c.get(t, 0) + 1
        return ', '.join('%s ×%d' % (k, v) for k, v in sorted(c.items()))

    if changed:
        bl = [doc.blocks[i] for i in sorted(changed)]
        short.append('✏ %d ligne(s) modifiée(s) : %s'
                     % (len(bl), count_by_table(b.table for b in bl)))
        det.append('LIGNES MODIFIÉES')
        for b in bl:
            det.append('  %s.%s TID %s (ligne ITF %d) : %d → %d sommet(s)'
                       % (b.table, b.attr, b.tid, b.obje_line + 1, len(b.verts), len(nb[b.idx])))
    moved = []
    for i, (x, y) in sorted(npt.items()):
        p = doc.points[i]
        if p.line not in delete and _fmt_pt(p, x, y) != _fmt_pt(p, p.x, p.y):
            moved.append((p, x, y))
    if moved:
        short.append('✏ %d point(s) déplacé(s) : %s'
                     % (len(moved), count_by_table(p.table for p, _, _ in moved)))
        det.append('POINTS DÉPLACÉS')
        for p, x, y in moved:
            det.append('  %s.%s TID %s (ligne ITF %d) : %s → %s  (Δ %.3f m)'
                       % (p.table, p.attr, p.tid, p.line + 1, _fmt_pt(p, p.x, p.y),
                          _fmt_pt(p, x, y), ((x - p.x) ** 2 + (y - p.y) ** 2) ** 0.5))
    if new_attrs:
        rows = []
        for li in sorted(new_attrs):
            r = doc.records[li]
            lay = doc.layouts.get((r.topic, r.table))
            old = doc.obje_values(li)
            diffs = []
            for k, v in enumerate(new_attrs[li]):
                if v != old[k]:
                    s = lay.slot_at(k) if lay else None
                    name = (s.name + ('_z' if s and s.kind == 'coord' else '')) if s \
                        else 'valeur %d' % (k + 1)
                    diffs.append('%s : %s → %s' % (name, _label(s, old[k]), _label(s, v)))
            if diffs:
                rows.append((r, diffs))
        if rows:
            short.append('✏ %d objet(s) aux attributs modifiés : %s'
                         % (len(rows), count_by_table(r.table for r, _ in rows)))
            det.append('ATTRIBUTS MODIFIÉS')
            for r, diffs in rows:
                det.append('  %s TID %s (ligne ITF %d) : %s'
                           % (r.table, r.tid, r.line + 1, ' ; '.join(diffs)))
    if delete:
        recs = [doc.records[ln] for ln in sorted(delete)]
        casc = [r for r in recs if r.line not in direct]
        short.append('🗑 %d objet(s) supprimé(s) : %s'
                     % (len(recs), count_by_table(r.table for r in recs if r.line in direct))
                     + (' + %d en cascade (%s)' % (len(casc), count_by_table(r.table for r in casc))
                        if casc else ''))
        det.append('OBJETS SUPPRIMÉS (ligne OBJE + géométrie)')
        for r in recs:
            det.append('  %s TID %s (ligne ITF %d)%s'
                       % (r.table, r.tid, r.line + 1, '' if r.line in direct else '  [cascade]'))
    if errors:
        short.append('⚠ %d problème(s) de nœud (voir la couche « Contrôle nœuds »)' % len(errors))
        det.append('CONTRÔLE DES NŒUDS')
        for e in errors:
            det.append('  %s — %s TID %s (ligne ITF %s)%s à %.3f / %.3f'
                       % (e['type'], e['table'], e['tid_ligne'], e.get('ligne_itf', '?'),
                          (' / TID %s' % e['tid_autre']) if e['tid_autre'] else '',
                          e['x'], e['y']))
    else:
        short.append('✔ Contrôle des nœuds : aucun problème')
    if attr_err:
        short.append('⚠ %d attribut(s) invalide(s), NON écrit(s)' % len(attr_err))
        det.append('ATTRIBUTS INVALIDES (non écrits)')
        det.extend('  ' + e for e in attr_err)
    return '\n'.join(short), '\n'.join(det)


def summary_box(parent, summary, details, warn=False):
    box = QMessageBox(parent)
    box.setWindowTitle(TITLE + ' — résumé avant enregistrement')
    box.setIcon(QMessageBox.Warning if warn else QMessageBox.Question)
    box.setText('Changements qui seront écrits dans l\'ITF :')
    box.setInformativeText(summary + '\n\nEnregistrer ?')
    box.setDetailedText(details)
    box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
    box.setDefaultButton(QMessageBox.No if warn else QMessageBox.Yes)
    try:  # boîte plus large (QMessageBox ignore setMinimumWidth)
        from qgis.PyQt.QtWidgets import QSpacerItem, QSizePolicy
        lay = box.layout()
        lay.addItem(QSpacerItem(720, 0, QSizePolicy.Minimum, QSizePolicy.Expanding),
                    lay.rowCount(), 0, 1, lay.columnCount())
    except Exception:  # noqa
        pass
    return box


# ----------------------------------------------------------------------
# Lecture des couches -> modifications (sans QGIS au-delà de getFeatures)
# ----------------------------------------------------------------------
def collect(layers, doc):
    """Lit les couches et compare au document.
    Retourne dict : new_blocks, new_points, changed, new_attrs, attr_err,
    direct, delete, notes."""
    recs, pts, blks = index_doc(doc)
    notes = []
    new_blocks, new_points = {}, {}
    attr_new, attr_err = {}, []
    direct = set()
    added = 0
    for lyr in layers:
        key = _key(lyr)
        lay = doc.layouts.get(key)
        if lay is None:
            continue
        kind = lyr.customProperty(P_KIND)
        geom = lyr.customProperty(P_GEOM)
        main = _is_main(lyr)
        if kind == 'table':
            expected = dict((li, li) for li in recs.get(key, []))
        elif kind == 'point':
            expected = dict((p.idx, p.line) for p in pts.get((key, geom), []))
        else:
            expected = dict((b.idx, b.obje_line) for b in blks.get((key, geom), []))
        seen = set()
        for f in lyr.getFeatures():
            try:
                li, gi = int(f[F_REC]), int(f[F_GEO])
            except Exception:  # noqa
                added += 1
                continue
            g = li if kind == 'table' else gi
            if expected.get(g) != li:
                added += 1
                continue
            seen.add(g)
            if kind == 'point':
                if f.geometry().isEmpty():
                    notes.append('%s TID %s (ligne ITF %d) : point sans géométrie, non réécrit.'
                                 % (lyr.name(), f[F_TID], li + 1))
                else:
                    pt = f.geometry().asPoint()
                    new_points[gi] = (pt.x(), pt.y())
            elif kind == 'line':
                parts = geom_to_parts(f.geometry())
                if not parts:
                    notes.append('%s TID %s (ligne ITF %d) : géométrie illisible, non réécrite.'
                                 % (lyr.name(), f[F_TID], li + 1))
                else:
                    new_blocks[gi] = ItfDoc.block_lines_from_parts(parts, doc.blocks[gi].dec)
            if main:
                _collect_attrs(f, doc, lay, li, attr_new, attr_err)
        direct |= set(expected[g] for g in expected if g not in seen)
    delete = doc.cascade(direct) if direct else set()
    if added:
        notes.append('%d entité(s) ajoutée(s) ignorée(s) (pas de création d\'objet).' % added)
    for bi in [bi for bi in new_blocks if doc.blocks[bi].obje_line in delete]:
        del new_blocks[bi]
    for pi in [pi for pi in new_points if doc.points[pi].line in delete]:
        del new_points[pi]
    changed = set(bi for bi, txt in new_blocks.items()
                  if txt != doc.original_block_lines(doc.blocks[bi]))
    new_attrs = {}
    for li, toks in attr_new.items():
        if li in delete:
            continue
        r = doc.records[li]
        ok, err = doc.check_attrs(li, ' '.join(toks))
        if err:
            attr_err.append('%s TID %s (ligne ITF %d) : %s' % (r.table, r.tid, li + 1, err))
        else:
            new_attrs[li] = ok
    return {'new_blocks': new_blocks, 'new_points': new_points, 'changed': changed,
            'new_attrs': new_attrs, 'attr_err': attr_err, 'direct': direct,
            'delete': delete, 'notes': notes}


def _collect_attrs(f, doc, lay, li, attr_new, attr_err):
    """Champs attributs d'une entité -> jetons OBJE (validés un par un)."""
    old = doc.obje_values(li)
    if len(old) != lay.ntok:
        return                       # objet non conforme au modèle : pas d'édition
    r = doc.records[li]
    new = list(old)
    errs = []

    def put(pos, s, name):
        v = f[name]
        v = '' if _null(v) else str(v).strip()
        if v == '':
            v = UNDEF
        if v == old[pos]:
            return
        if any(c.isspace() for c in v):
            errs.append('%s : « %s » contient un espace (utiliser « _ »)' % (name, v))
        elif v == UNDEF and not s.optional:
            errs.append('%s : obligatoire, ne peut pas être non défini' % name)
        elif s.leaves and v != UNDEF and not (v.isdigit() and int(v) < len(s.leaves)):
            errs.append('%s : « %s » n\'est pas une valeur de l\'énumération' % (name, v))
        elif s.maxlen and v != UNDEF and len(v) > s.maxlen:
            errs.append('%s : %d caractères (max. TEXT*%d)' % (name, len(v), s.maxlen))
        else:
            new[pos] = v
    for s in lay.values():
        put(s.pos, s, s.name)
    for s in _z_slots(lay):
        put(s.pos + 2, s, s.name + '_z')
    for e in errs:
        attr_err.append('%s TID %s (ligne ITF %d) : %s' % (r.table, r.tid, li + 1, e))
    if new != old:
        attr_new[li] = new


def _parts_from_lines(lines):
    """Lignes ITF STPT/LIPT/ARCP -> parts (pour le contrôle)."""
    from .itf_core import Block
    verts = []
    for t in lines:
        k, x, y = t.split()[:3]
        verts.append((k, float(x), float(y)))
    return Block(verts=verts).parts()


def node_errors(doc, res, full=False):
    """Contrôle des nœuds sur les lignes (modifiées / supprimées, ou tout)."""
    nb, changed, dele = res['new_blocks'], res['changed'], res['delete']
    lines = []
    for b in doc.blocks:
        if b.obje_line in dele:
            continue
        parts = _parts_from_lines(nb[b.idx]) if b.idx in changed else b.parts()
        lines.append({'key': b.idx, 'group': (b.topic, b.table), 'tid': b.tid, 'parts': parts})
    spots = {}
    if full:
        errors = check_nodes(lines)
        for ln in lines:
            pm = ln['parts']
            spots.setdefault(ln['group'], []).extend([pm[0][1][0], pm[-1][1][-1]])
    else:
        errors = check_nodes(lines, changed=changed) if changed else []
        for ln in lines:
            if ln['key'] in changed:
                pm = ln['parts']
                spots.setdefault(ln['group'], []).extend([pm[0][1][0], pm[-1][1][-1]])
        for b in doc.blocks:
            if b.obje_line in dele:
                spots.setdefault((b.topic, b.table), []).extend(
                    [(b.verts[0][1], b.verts[0][2]), (b.verts[-1][1], b.verts[-1][2])])
    errors += check_dangles(lines, spots)
    for e in errors:      # n° de ligne ITF de la ligne en cause
        e['ligne_itf'] = doc.blocks[e['key_ligne']].obje_line + 1
    return errors


# ----------------------------------------------------------------------
# Plugin
# ----------------------------------------------------------------------
class ItfEditPlugin(object):
    def __init__(self, iface):
        self.iface = iface
        self.actions = []
        self._ili_cache = {}
        self._last = None
        self._last_summary = ('', '')

    # ------------------------------------------------------------------ UI
    def initGui(self):
        icon = QIcon(os.path.join(os.path.dirname(__file__), 'icon.png'))
        self.menu = '&ITF Edit'
        self.toolbar = self.iface.addToolBar('ITF Edit')
        self.toolbar.setObjectName('ITFEditToolbar')
        specs = [
            (icon, 'Ouvrir un ITF + son modèle ILI (éditable)…', self.open_itf, True),
            (QIcon(':/images/themes/default/checks/MissingVertex.svg'),
             'Contrôle des nœuds (lignes modifiées/supprimées)', self.check_modified, True),
            (None, 'Contrôle des nœuds (tout le fichier)', self.check_all, False),
            (QIcon(':/images/themes/default/mActionFileSaveAs.svg'),
             'Enregistrer l\'ITF modifié…', self.save_itf, True),
        ]
        for ic, text, cb, tb in specs:
            a = QAction(ic, text, self.iface.mainWindow()) if ic else \
                QAction(text, self.iface.mainWindow())
            a.triggered.connect(lambda checked=False, f=cb: f())
            self.iface.addPluginToVectorMenu(self.menu, a)
            if tb:
                self.toolbar.addAction(a)
            self.actions.append(a)

    def unload(self):
        for a in self.actions:
            self.iface.removePluginVectorMenu(self.menu, a)
        del self.toolbar
        self.actions = []

    def _msg(self, text, level=Qgis.Info, dur=6):
        self.iface.messageBar().pushMessage(TITLE, text, level, dur)

    # --------------------------------------------------------------- model
    def _layouts(self, ili_path):
        st = os.stat(ili_path).st_mtime
        c = self._ili_cache.get(ili_path)
        if c is None or c[0] != st:
            model = ili1.read(ili_path)
            c = (st, model, ili1.layouts(model))
            self._ili_cache[ili_path] = c
        return c[1], c[2]

    def _ask_ili(self, itf_path):
        """Dialogue du modèle : propose <MODL>.ili à côté de l'ITF s'il existe."""
        s = QSettings()
        folder = os.path.dirname(itf_path)
        guess = ''
        try:
            with open(itf_path, 'rb') as f:
                for _ in range(50):
                    ln = f.readline().decode('latin-1')
                    if ln.startswith('MODL'):
                        name = ln[5:].strip().lower()
                        for d in (folder, s.value('itfedit/ili_dir', '')):
                            if d and os.path.isdir(d):
                                for fn in os.listdir(d):
                                    if fn.lower() == name + '.ili':
                                        guess = os.path.join(d, fn)
                                        break
                            if guess:
                                break
                        break
        except Exception:  # noqa
            pass
        start = guess or s.value('itfedit/ili_dir', folder)
        path, _ = QFileDialog.getOpenFileName(
            self.iface.mainWindow(), 'Modèle INTERLIS 1 de l\'ITF (obligatoire)', start,
            'Modèle INTERLIS (*.ili *.ILI);;Tous (*)')
        if path:
            s.setValue('itfedit/ili_dir', os.path.dirname(path))
        return path

    # ---------------------------------------------------------------- open
    def open_itf(self, path=None, ili_path=None):
        parent = self.iface.mainWindow()
        if not path:
            path, _ = QFileDialog.getOpenFileName(
                parent, 'Ouvrir un ITF', QSettings().value('itfedit/itf_dir', ''),
                'INTERLIS 1 (*.itf *.ITF);;Tous (*)')
            if not path:
                return None
            QSettings().setValue('itfedit/itf_dir', os.path.dirname(path))
        if not ili_path:
            ili_path = self._ask_ili(path)
        if not ili_path:
            QMessageBox.warning(parent, TITLE,
                                'Le modèle INTERLIS (.ili) est obligatoire : ouverture annulée.')
            return None
        try:
            model, layouts = self._layouts(ili_path)
        except Exception as e:  # noqa
            QMessageBox.critical(parent, TITLE, 'Modèle illisible :\n%s\n\n%s' % (ili_path, e))
            return None
        try:
            doc = ItfDoc(path, layouts)
        except Exception as e:  # noqa
            QMessageBox.critical(parent, TITLE, 'Lecture de l\'ITF impossible :\n%s' % e)
            return None
        if doc.model and doc.model != model.name:
            r = QMessageBox.question(
                parent, TITLE,
                'L\'ITF déclare le modèle « %s » mais le fichier .ili est « %s ».\n'
                'Continuer quand même ?' % (doc.model, model.name))
            if r != QMessageBox.Yes:
                return None
        unknown = [t for t in doc.tables if t not in layouts]
        crs = EPSG[doc.crs]
        uid = uuid.uuid4().hex
        base = os.path.splitext(os.path.basename(path))[0]

        prj = QgsProject.instance()
        root = prj.layerTreeRoot()
        top = root.insertGroup(0, base)
        layers = []
        groups = {}
        centroids = {}
        for key in doc.tables:
            lay = layouts.get(key)
            if lay is None:
                continue
            topic, table = key
            if topic not in groups:
                groups[topic] = top.addGroup(topic)
            geoms = lay.geometries()
            specs = []
            if not geoms:
                specs.append(('table', table, '', True))
            for i, (gk, gname, _) in enumerate(geoms):
                specs.append((gk, table if i == 0 else '%s (%s)' % (table, gname), gname,
                              i == 0))
            for kind, name, gname, main in specs:
                lyr = make_layer(kind, name, crs, lay, main)
                for k, v in ((P_UID, uid), (P_SRC, path), (P_ILI, ili_path), (P_KIND, kind),
                             (P_TABLE, '%s\t%s' % key), (P_GEOM, gname),
                             (P_MAIN, '1' if main else '0')):
                    lyr.setCustomProperty(k, v)
                s = lay.slot(gname) if kind == 'point' else None
                style_layer(lyr, topic, bool(s and s.centroid), table)
                prj.addMapLayer(lyr, False)
                groups[topic].addLayer(lyr)
                layers.append(lyr)
        fill_layers(layers, doc)
        for lyr in layers:
            node = root.findLayer(lyr.id())
            if node is None:
                continue
            # « Afficher le nombre d'entités » natif de QGIS (aussi [0] si vide)
            node.setCustomProperty('showFeatureCount', True)
            if lyr.featureCount() == 0:
                node.setItemVisibilityChecked(False)   # table vide : décochée
        for g in groups.values():
            g.setExpanded(False)
        if layers:
            self.iface.setActiveLayer(layers[0])
        self._zoom(doc, layers)
        msg = '%s : %d table(s) dans %d topic(s) (modèle %s). Passez en mode édition ' \
              'pour modifier.' % (os.path.basename(path), len(layers), len(groups), model.name)
        level = Qgis.Info
        if doc.mismatch:
            msg += ' ⚠ Objets non conformes au modèle (attributs non éditables) dans : %s.' \
                   % ', '.join(t for _, t in sorted(doc.mismatch))
            level = Qgis.Warning
        if unknown:
            msg += ' ⚠ Tables absentes du modèle (non affichées, laissées telles quelles) : %s.' \
                   % ', '.join(t for _, t in unknown)
            level = Qgis.Warning
        self._msg(msg, level, 15 if level == Qgis.Warning else 8)
        return layers

    def _zoom(self, doc, layers):
        """Emprise des données (sans les grands périmètres / limites)."""
        xs = [p.x for p in doc.points]
        ys = [p.y for p in doc.points]
        if not xs:
            for b in doc.blocks:
                if not b.table.endswith('_Perimetre'):
                    xs += [v[1] for v in b.verts]
                    ys += [v[2] for v in b.verts]
        if not xs:
            return
        xs.sort()
        ys.sort()
        k = len(xs) // 50              # ignore 2 % d'extrêmes de chaque côté
        x0, x1, y0, y1 = xs[k], xs[-1 - k], ys[k], ys[-1 - k]
        d = max(x1 - x0, y1 - y0, 40) * 0.08
        rect = QgsRectangle(x0 - d, y0 - d, x1 + d, y1 + d)
        cv = self.iface.mapCanvas()
        cv.setExtent(rect)
        # QGIS zoome sur l'emprise totale au 1er ajout : on réapplique après
        QTimer.singleShot(0, lambda: (cv.setExtent(rect), cv.refresh()))

    # ------------------------------------------------------------- helpers
    def _current(self):
        """Couches de l'ITF actif -> (couches, source itf, modèle ili)."""
        prj = QgsProject.instance()
        uids = {}
        for lyr in prj.mapLayers().values():
            u = lyr.customProperty(P_UID)
            if u:
                uids.setdefault(u, []).append(lyr)
        if not uids:
            self._msg('Aucun ITF ouvert avec ITF Edit.', Qgis.Warning)
            return None
        act = self.iface.activeLayer()
        u = act.customProperty(P_UID) if act else None
        if u not in uids:
            if len(uids) == 1:
                u = list(uids)[0]
            else:
                names = {}
                for k, lst in uids.items():
                    names[os.path.basename(lst[0].customProperty(P_SRC) or '')
                          + ' [' + k[:6] + ']'] = k
                item, ok = QInputDialog.getItem(self.iface.mainWindow(), TITLE,
                                                'Quel ITF ?', sorted(names), 0, False)
                if not ok:
                    return None
                u = names[item]
        lst = uids[u]
        return lst, lst[0].customProperty(P_SRC), lst[0].customProperty(P_ILI)

    def _load(self):
        cur = self._current()
        if not cur:
            return None
        layers, src, ili = cur
        try:
            _, layouts = self._layouts(ili)
        except Exception as e:  # noqa
            QMessageBox.critical(self.iface.mainWindow(), TITLE,
                                 'Modèle illisible :\n%s\n\n%s' % (ili, e))
            return None
        doc = ItfDoc(src, layouts)
        res = collect(layers, doc)
        self._last = res
        return layers, src, doc, res

    def _crs(self, layers):
        for lyr in layers:
            if lyr.customProperty(P_KIND) != 'table':
                return lyr.crs().authid()
        return EPSG[None]

    def _show_errors(self, errors, crs, title):
        prj = QgsProject.instance()
        for lyr in list(prj.mapLayers().values()):
            if lyr.customProperty('itfedit/errors'):
                prj.removeMapLayer(lyr.id())
        if not errors:
            return None
        el = QgsVectorLayer('Point?crs=%s' % crs, title, 'memory')
        el.dataProvider().addAttributes([
            QgsField('erreur', QVariant.String), QgsField('topic', QVariant.String),
            QgsField('table', QVariant.String), QgsField('tid_ligne', QVariant.String),
            QgsField('tid_autre', QVariant.String), QgsField(F_LINE, QVariant.Int)])
        el.updateFields()
        feats = []
        for e in errors:
            f = QgsFeature(el.fields())
            f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(e['x'], e['y'])))
            f.setAttributes([e['type'], e['topic'], e['table'], e['tid_ligne'],
                             e['tid_autre'], e.get('ligne_itf')])
            feats.append(f)
        el.dataProvider().addFeatures(feats)
        el.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple(
            {'name': 'circle', 'color': '0,0,0,0', 'size': '5',
             'outline_color': '255,0,255', 'outline_width': '0.6'})))
        el.setCustomProperty('itfedit/errors', True)
        prj.addMapLayer(el, False)
        prj.layerTreeRoot().insertLayer(0, el)      # au-dessus, sans groupe
        return el

    # --------------------------------------------------------------- check
    def check_modified(self):
        return self._check(full=False)

    def check_all(self):
        return self._check(full=True)

    def _check(self, full):
        got = self._load()
        if not got:
            return None
        layers, src, doc, res = got
        if not full and not res['changed'] and not res['delete']:
            self._msg('Aucune ligne modifiée ni supprimée.')
            self._show_errors([], None, '')
            return []
        errors = node_errors(doc, res, full)
        self._show_errors(errors, self._crs(layers), 'Contrôle nœuds')
        if errors:
            self._msg('%d problème(s) de nœud — voir la couche « Contrôle nœuds ».'
                      % len(errors), Qgis.Warning, 10)
        else:
            self._msg('Contrôle des nœuds : aucun problème (%s).'
                      % ('tout le fichier' if full else
                         '%d ligne(s) modifiée(s), %d objet(s) supprimé(s)'
                         % (len(res['changed']), len(res['delete']))), Qgis.Success)
        return errors

    # ---------------------------------------------------------------- save
    def save_itf(self, out_path=None, interactive=True):
        got = self._load()
        if not got:
            return None
        layers, src, doc, res = got
        nb, npt, changed = res['new_blocks'], res['new_points'], res['changed']
        direct, delete = res['direct'], res['delete']
        new_attrs, attr_err, notes = res['new_attrs'], res['attr_err'], res['notes']
        pts_changed = sum(1 for i, (x, y) in npt.items()
                          if _fmt_pt(doc.points[i], x, y)
                          != _fmt_pt(doc.points[i], doc.points[i].x, doc.points[i].y))
        if attr_err:
            notes.append('%d attribut(s) invalide(s) non écrit(s).' % len(attr_err))
        if not changed and not pts_changed and not delete and not new_attrs:
            self._msg('Aucune modification à enregistrer.'
                      + (' ' + ' '.join(notes) if notes else ''),
                      Qgis.Warning if attr_err else Qgis.Info, 10)
            return None

        errors = node_errors(doc, res) if (changed or delete) else []
        self._show_errors(errors, self._crs(layers), 'Contrôle nœuds')
        summary, details = build_summary(doc, nb, changed, npt, new_attrs, attr_err,
                                         direct, delete, errors)
        self._last_summary = (summary, details)
        if interactive:
            box = summary_box(self.iface.mainWindow(), summary, details,
                              warn=bool(errors or attr_err))
            if box.exec_() != QMessageBox.Yes:
                self._msg('Enregistrement annulé.')
                return None
        if not out_path:
            base, ext = os.path.splitext(src)
            out_path, _ = QFileDialog.getSaveFileName(
                self.iface.mainWindow(), 'Enregistrer l\'ITF modifié',
                base + '_modif' + (ext or '.itf'), 'INTERLIS 1 (*.itf *.ITF)')
            if not out_path:
                return None
        text, n_b, n_p, n_d, n_a = doc.apply(nb, npt, delete, new_attrs)
        ItfDoc.write(out_path, text)

        # les couches repartent du nouveau fichier (n° de ligne à jour)
        editing = []
        for lyr in layers:
            lyr.setCustomProperty(P_SRC, out_path)
            if lyr.isEditable():
                editing.append(lyr)
                lyr.commitChanges(True)
        fill_layers(layers, ItfDoc(out_path, doc.layouts))
        for lyr in editing:
            lyr.startEditing()
        msg = 'Enregistré : %s — %d ligne(s), %d point(s), %d objet(s) aux attributs ' \
              'modifiés, %d objet(s) supprimé(s).' % (os.path.basename(out_path), n_b, n_p,
                                                     n_a, n_d)
        if errors:
            msg += ' ⚠ %d problème(s) de nœud.' % len(errors)
        if notes:
            msg += ' ' + ' '.join(notes)
        self._msg(msg, Qgis.Warning if (errors or notes) else Qgis.Success, 12)
        return {'path': out_path, 'lines': n_b, 'points': n_p, 'deleted': n_d, 'attrs': n_a,
                'summary': summary, 'attr_errors': attr_err, 'errors': errors,
                'notes': notes}
