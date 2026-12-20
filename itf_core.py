# -*- coding: utf-8 -*-
"""Lecture / réécriture minimale d'un ITF INTERLIS 1.

Principe : le fichier est gardé ligne par ligne, octet pour octet.
Seules les lignes de géométrie modifiées sont réécrites :
  - blocs STPT/LIPT/ARCP ... ELIN  (lignes, arcs conservés)
  - paires de coordonnées dans les lignes OBJE (points, positions de textes...)
Avec un modèle (ili1.layouts), chaque valeur OBJE est rattachée à son
attribut et chaque polyligne à son attribut ; sans modèle, les coordonnées
sont devinées (paires de nombres dans les plages suisses).
Aucune dépendance QGIS ici (testable seul).
"""
import math
import re

NUM_RE = re.compile(r'^-?\d+\.\d+$')
TOK_RE = re.compile(r'\S+')

# Plages de coordonnées suisses (MN95 / MN03)
RANGES = {
    'MN95': ((2480000.0, 2840000.0), (1070000.0, 1300000.0)),
    'MN03': ((480000.0, 840000.0), (70000.0, 300000.0)),
}


def _in_range(x, y):
    for name, ((x0, x1), (y0, y1)) in RANGES.items():
        if x0 <= x <= x1 and y0 <= y <= y1:
            return name
    return None


def _split_end(line):
    """'STPT 1 2 \\r\\n' -> ('STPT 1 2', ' \\r\\n')  (contenu, suffixe d'origine)"""
    body = line.rstrip('\r\n')
    end = line[len(body):]
    stripped = body.rstrip()
    return stripped, body[len(stripped):] + end


def _decimals(tok):
    return len(tok.split('.', 1)[1]) if '.' in tok else 0


class Block(object):
    """Une polyligne STPT...ELIN."""
    __slots__ = ('idx', 'topic', 'table', 'tid', 'attrs', 'obje_line',
                 'first', 'elin', 'verts', 'dec', 'slot', 'attr')

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)

    # verts : liste de (type, x, y) type in STPT/LIPT/ARCP
    def parts(self):
        """Découpe en morceaux ('L', [pts]) / ('A', [pts]) façon CompoundCurve."""
        parts = []
        cur = (self.verts[0][1], self.verts[0][2])
        i = 1
        v = self.verts
        while i < len(v):
            kind = v[i][0]
            if kind == 'ARCP' and i + 1 < len(v):
                mid = (v[i][1], v[i][2])
                end = (v[i + 1][1], v[i + 1][2])
                if parts and parts[-1][0] == 'A':
                    parts[-1][1].extend([mid, end])
                else:
                    parts.append(('A', [cur, mid, end]))
                cur = end
                i += 2
            else:
                p = (v[i][1], v[i][2])
                if parts and parts[-1][0] == 'L':
                    parts[-1][1].append(p)
                else:
                    parts.append(('L', [cur, p]))
                cur = p
                i += 1
        return parts

    def wkt(self):
        fmt = '%.{0}f %.{0}f'.format(self.dec)
        txt = []
        for kind, pts in self.parts():
            s = '(' + ', '.join(fmt % p for p in pts) + ')'
            txt.append(('CIRCULARSTRING' + s) if kind == 'A' else s)
        return 'COMPOUNDCURVE(' + ', '.join(txt) + ')'


class PointRef(object):
    """Une paire de coordonnées dans une ligne OBJE."""
    __slots__ = ('idx', 'topic', 'table', 'tid', 'attrs', 'line', 'num', 'kx', 'ky',
                 'sx', 'sy', 'x', 'y', 'dx', 'dy', 'attr', 'centroid')

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


class Record(object):
    """Un objet ITF : ligne OBJE (+ CONT) et ses blocs de géométrie."""
    __slots__ = ('line', 'end', 'topic', 'table', 'tid', 'ref')

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


# tables dépendantes supprimées en cascade (1er attribut = TID de l'objet)
DEPENDENT_PREFIXES = ('Pos', 'Symbole')


class ItfDoc(object):
    def __init__(self, path, layouts=None):
        self.path = path
        self.layouts = layouts or {}     # {(topic, table): ili1.Layout}
        self.tables = []                 # [(topic, table)] dans l'ordre du fichier
        self.model = None                # nom du modèle (ligne MODL)
        with open(path, 'rb') as f:
            raw = f.read()
        # latin-1 : aller-retour sans perte, quel que soit l'encodage réel
        self.lines = raw.decode('latin-1').splitlines(True)
        self.blocks = []
        self.points = []
        self.records = {}      # ligne OBJE -> Record
        self.crs = None
        self._parse()

    # ------------------------------------------------------------------
    def _close_record(self, i):
        r = getattr(self, '_open', None)
        if r is not None:
            r.end = i
            self.records[r.line] = r
        self._open = None

    def _parse(self):
        self._open = None
        self.mismatch = set()   # tables dont des objets ne suivent pas le modèle
        topic = table = None
        rec = None          # (tid, attrs, obje_line)
        slot = 0
        cur = None          # bloc en cours
        lines = self.lines
        n = len(lines)
        i = 0
        while i < n:
            body = lines[i].strip()
            kw = body[:4]
            if kw == 'TOPI':
                topic = body[5:].strip()
            elif kw == 'MODL':
                self.model = body[5:].strip()
            elif kw == 'TABL':
                self._close_record(i)
                table = body[5:].strip()
                self.tables.append((topic, table))
                rec = None
            elif kw in ('ETAB', 'ETOP', 'EMOD', 'ENDE'):
                self._close_record(i)
                rec = None
            elif kw == 'OBJE':
                self._close_record(i)
                self._parse_obje(i, topic, table)
                toks = body.split()
                rec = (toks[1] if len(toks) > 1 else '', ' '.join(toks[2:]), i)
                slot = 0          # rang de la prochaine polyligne de l'objet
                self._open = Record(line=i, end=None, topic=topic, table=table,
                                    tid=toks[1] if len(toks) > 1 else '',
                                    ref=toks[2] if len(toks) > 2 else None)
            elif kw == 'STPT' and rec is not None:
                cur = Block(idx=len(self.blocks), topic=topic, table=table,
                            tid=rec[0], attrs=rec[1], obje_line=rec[2],
                            first=i, elin=None, verts=[], dec=3, slot=slot, attr=None)
                lay = self.layouts.get((topic, table))
                if lay is not None and slot < len(lay.polylines):
                    cur.attr = lay.polylines[slot]
                t = body.split()
                cur.dec = _decimals(t[1])
                cur.verts.append(('STPT', float(t[1]), float(t[2])))
            elif kw in ('LIPT', 'ARCP') and cur is not None:
                t = body.split()
                cur.verts.append((kw, float(t[1]), float(t[2])))
            elif kw == 'ELIN':
                if rec is not None:
                    slot += 1      # ELIN seul = polyligne non définie
                if cur is not None:
                    cur.elin = i
                    self.blocks.append(cur)
                    if self.crs is None:
                        self.crs = _in_range(cur.verts[0][1], cur.verts[0][2])
                cur = None
            i += 1
        self._close_record(n)
        if self.crs is None and self.points:
            self.crs = _in_range(self.points[0].x, self.points[0].y)

    def _parse_obje(self, i, topic, table):
        line = self.lines[i]
        toks = [(m.group(0), m.start(), m.end())
                for m in TOK_RE.finditer(line.rstrip('\r\n'))]
        tid = toks[1][0] if len(toks) > 1 else ''
        attrs = ' '.join(t[0] for t in toks[2:])
        lay = self.layouts.get((topic, table))
        if lay is not None:
            if len(toks) - 2 == lay.ntok:
                num = 0
                for s in lay.coords():
                    k = s.pos + 2
                    a, b = toks[k][0], toks[k + 1][0]
                    if not (NUM_RE.match(a) and NUM_RE.match(b)):
                        continue              # coordonnée non définie (@)
                    num += 1
                    x, y = float(a), float(b)
                    self.points.append(PointRef(
                        idx=len(self.points), topic=topic, table=table,
                        tid=tid, attrs=attrs, line=i, num=num, kx=k, ky=k + 1,
                        sx=(toks[k][1], toks[k][2]),
                        sy=(toks[k + 1][1], toks[k + 1][2]),
                        x=x, y=y, dx=_decimals(a), dy=_decimals(b),
                        attr=s.name, centroid=s.centroid))
                    if self.crs is None:
                        self.crs = _in_range(x, y)
                return
            self.mismatch.add((topic, table))   # non conforme : on devine
        k = 2                       # on saute OBJE et le TID
        num = 0
        while k + 1 < len(toks):
            a, b = toks[k][0], toks[k + 1][0]
            if NUM_RE.match(a) and NUM_RE.match(b):
                x, y = float(a), float(b)
                if _in_range(x, y):
                    num += 1
                    self.points.append(PointRef(
                        idx=len(self.points), topic=topic, table=table,
                        tid=tid, attrs=attrs, line=i, num=num, kx=k, ky=k + 1,
                        sx=(toks[k][1], toks[k][2]),
                        sy=(toks[k + 1][1], toks[k + 1][2]),
                        x=x, y=y, dx=_decimals(a), dy=_decimals(b),
                        attr=None, centroid=False))
                    k += 2
                    continue
            k += 1

    # ------------------------------------------------------------------
    @staticmethod
    def block_lines_from_parts(parts, dec):
        """parts : liste ('L'|'A', [(x,y),...]) contiguës -> lignes ITF."""
        fmt = '%.{0}f %.{0}f'.format(dec)
        out = []
        first = True
        for kind, pts in parts:
            if first:
                out.append('STPT ' + fmt % pts[0])
                first = False
            rest = pts[1:]
            if kind == 'A':
                for j in range(0, len(rest) - 1, 2):
                    out.append('ARCP ' + fmt % rest[j])
                    out.append('LIPT ' + fmt % rest[j + 1])
            else:
                for p in rest:
                    out.append('LIPT ' + fmt % p)
        return out

    def original_block_lines(self, b):
        return [_split_end(self.lines[j])[0] for j in range(b.first, b.elin)]

    def cascade(self, rec_lines):
        """Ajoute les objets dépendants (Pos*/Symbole* du même topic dont le
        1er attribut est le TID d'un objet supprimé). Retourne l'ensemble complet."""
        out = set(rec_lines)
        by_topic = {}
        for ln in out:
            r = self.records[ln]
            by_topic.setdefault(r.topic, set()).add(r.tid)
        for r in self.records.values():
            if r.line in out or not r.table:
                continue
            if r.table.startswith(DEPENDENT_PREFIXES) and r.ref in by_topic.get(r.topic, ()):
                out.add(r.line)
        return out

    def geomless_tables(self):
        """Tables dont aucun objet n'a de géométrie (ni bloc STPT..ELIN, ni
        paire de coordonnées dans OBJE).
        Retourne [((topic, table), [lignes OBJE triées]), ...] dans l'ordre du fichier.
        Les tables vides (sans OBJE) ne sont pas listées."""
        with_geom = set(b.obje_line for b in self.blocks) | set(p.line for p in self.points)
        tables = {}
        order = []
        for li in sorted(self.records):
            r = self.records[li]
            key = (r.topic, r.table)
            if key not in tables:
                tables[key] = []
                order.append(key)
            tables[key].append(li)
        return [(k, tables[k]) for k in order
                if not any(li in with_geom for li in tables[k])]

    def obje_values(self, li):
        """Valeurs de la ligne OBJE après le TID (sans les lignes CONT)."""
        return [t[0] for t in self.obje_tokens(li)[2:]]

    def obje_tokens(self, li):
        """Jetons de la ligne OBJE : [(texte, début, fin), ...]"""
        return [(m.group(0), m.start(), m.end())
                for m in TOK_RE.finditer(self.lines[li].rstrip('\r\n'))]

    def has_cont(self, li):
        return li + 1 < len(self.lines) and self.lines[li + 1].startswith('CONT')

    def check_attrs(self, li, text):
        """Valide un nouveau texte d'attributs pour la ligne OBJE li.
        Retourne (liste_de_jetons, None) ou (None, message d'erreur)."""
        toks = self.obje_tokens(li)
        new = text.split()
        if self.has_cont(li):
            return None, 'objet sur plusieurs lignes (CONT) : édition des attributs non gérée'
        if len(new) != len(toks) - 2:
            return None, ('%d valeur(s) au lieu de %d (1 valeur par attribut, séparées par '
                          'un espace ; « @ » = non défini, « _ » à la place des espaces)'
                          % (len(new), len(toks) - 2))
        try:
            text.encode('latin-1')
        except UnicodeEncodeError:
            return None, 'caractère non représentable (ITF en latin-1)'
        return new, None

    def apply(self, new_blocks, new_points, delete=(), new_attrs=None):
        """new_blocks : {block_idx: [lignes sans fin]}
        new_points : {point_idx: (x, y)}
        delete     : lignes OBJE des objets à supprimer (objet entier)
        new_attrs  : {ligne OBJE: [jetons après le TID]} (déjà validés)
        Retourne (texte, nb_lignes, nb_points, nb_suppr, nb_attributs)."""
        lines = self.lines
        delete = set(delete)
        new_attrs = new_attrs or {}
        nb_b = nb_p = nb_a = 0
        # jetons à remplacer par ligne OBJE : {ligne: {index_jeton: texte}}
        per_line = {}
        for li, vals in new_attrs.items():
            if li in delete:
                continue
            toks = self.obje_tokens(li)
            reps = dict((k + 2, v) for k, v in enumerate(vals) if v != toks[k + 2][0])
            if reps:
                per_line[li] = reps
                nb_a += 1
        for idx, (x, y) in new_points.items():
            p = self.points[idx]
            if p.line in delete:
                continue
            tx = '%.*f' % (p.dx, x)
            ty = '%.*f' % (p.dy, y)
            if float(tx) == p.x and float(ty) == p.y:
                continue          # géométrie inchangée : le texte saisi fait foi
            d = per_line.setdefault(p.line, {})
            d[p.kx] = tx          # géométrie déplacée : elle l'emporte
            d[p.ky] = ty
            nb_p += 1
        changed_line = {}
        for li, reps in per_line.items():
            toks = self.obje_tokens(li)
            t = lines[li]
            for k in sorted(reps, reverse=True):
                a, b = toks[k][1], toks[k][2]
                t = t[:a] + reps[k] + t[b:]
            changed_line[li] = t
        # blocs remplacés
        block_at = {}
        for idx, new in new_blocks.items():
            b = self.blocks[idx]
            if b.obje_line in delete or new == self.original_block_lines(b):
                continue
            suffix = _split_end(lines[b.first])[1]
            block_at[b.first] = (b.elin, [t + suffix for t in new])
            nb_b += 1
        # reconstruction
        out = []
        i, n = 0, len(lines)
        while i < n:
            if i in delete:
                i = self.records[i].end
                continue
            if i in block_at:
                end, new = block_at[i]
                out.extend(new)
                i = end
                continue
            out.append(changed_line.get(i, lines[i]))
            i += 1
        return ''.join(out), nb_b, nb_p, len(delete), nb_a

    @staticmethod
    def write(path, text):
        with open(path, 'wb') as f:
            f.write(text.encode('latin-1'))


# ----------------------------------------------------------------------
# Contrôle des nœuds (équivalent du TOPO INVALID_NODE errid=114)
# ----------------------------------------------------------------------
def _seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 == 0:
        return math.hypot(p[0] - ax, p[1] - ay)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / l2))
    return math.hypot(p[0] - ax - t * dx, p[1] - ay - t * dy)


def _arc_dist(p, a, m, b):
    """Distance de p à l'arc a-m-b (cercle par 3 points)."""
    ax, ay = a
    mx, my = m
    bx, by = b
    d = 2 * (ax * (my - by) + mx * (by - ay) + bx * (ay - my))
    if abs(d) < 1e-12:
        return min(_seg_dist(p, a, m), _seg_dist(p, m, b))
    ux = ((ax * ax + ay * ay) * (my - by) + (mx * mx + my * my) * (by - ay)
          + (bx * bx + by * by) * (ay - my)) / d
    uy = ((ax * ax + ay * ay) * (bx - mx) + (mx * mx + my * my) * (ax - bx)
          + (bx * bx + by * by) * (mx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)

    def ang(q):
        return math.atan2(q[1] - uy, q[0] - ux)
    t0, tm, t1, tp = ang(a), ang(m), ang(b), ang(p)

    def ccw_between(s, e, t):
        return (t - s) % (2 * math.pi) <= (e - s) % (2 * math.pi)
    if ccw_between(t0, t1, tm):
        inside = ccw_between(t0, t1, tp)
    else:
        inside = ccw_between(t1, t0, tp)
    if inside:
        return abs(math.hypot(p[0] - ux, p[1] - uy) - r)
    return min(math.hypot(p[0] - ax, p[1] - ay), math.hypot(p[0] - bx, p[1] - by))


def _segments(parts):
    for kind, pts in parts:
        if kind == 'A':
            for j in range(0, len(pts) - 2, 2):
                yield ('A', pts[j], pts[j + 1], pts[j + 2])
        else:
            for j in range(len(pts) - 1):
                yield ('L', pts[j], pts[j + 1])


def check_nodes(lines, changed=None, tol=0.0005, cell=50.0):
    """lines : liste de dicts {key, group, tid, parts}
       group : (topic, table) ; seules les lignes d'un même groupe se testent.
       changed : ensemble de keys ; si fourni, seuls les cas impliquant une
                 ligne modifiée sont rapportés.
    Erreur = extrémité d'une ligne M posée sur l'intérieur d'une ligne L
    (sommet intérieur -> L traverse le nœud sans être coupée, ou milieu de
    segment -> nœud absent de L)."""
    errors = []
    by_group = {}
    for ln in lines:
        by_group.setdefault(ln['group'], []).append(ln)
    for group, lst in by_group.items():
        grid = {}
        segs = {}
        for ln in lst:
            sl = list(_segments(ln['parts']))
            segs[ln['key']] = sl
            for s in sl:
                pts = s[1:]
                x0 = min(p[0] for p in pts) - tol
                x1 = max(p[0] for p in pts) + tol
                y0 = min(p[1] for p in pts) - tol
                y1 = max(p[1] for p in pts) + tol
                if s[0] == 'A':      # marge pour le renflement de l'arc
                    r = math.hypot(x1 - x0, y1 - y0)
                    x0 -= r; x1 += r; y0 -= r; y1 += r
                for gx in range(int(x0 // cell), int(x1 // cell) + 1):
                    for gy in range(int(y0 // cell), int(y1 // cell) + 1):
                        grid.setdefault((gx, gy), set()).add(ln['key'])
        info = dict((ln['key'], ln) for ln in lst)
        seen = set()
        for m in lst:
            pm = m['parts']
            ends = [pm[0][1][0], pm[-1][1][-1]]
            for p in ends:
                cand = grid.get((int(p[0] // cell), int(p[1] // cell)), ())
                for lk in cand:
                    if lk == m['key']:
                        continue
                    if changed is not None and lk not in changed and m['key'] not in changed:
                        continue
                    L = info[lk]
                    lp = L['parts']
                    le = [lp[0][1][0], lp[-1][1][-1]]
                    if any(math.hypot(p[0] - q[0], p[1] - q[1]) <= tol for q in le):
                        continue
                    dmin = min((_seg_dist(p, s[1], s[2]) if s[0] == 'L'
                                else _arc_dist(p, s[1], s[2], s[3]))
                               for s in segs[lk])
                    if dmin > tol:
                        continue
                    on_vertex = any(math.hypot(p[0] - q[0], p[1] - q[1]) <= tol
                                    for _, pts in lp for q in pts)
                    k = (lk, round(p[0], 3), round(p[1], 3))
                    if k in seen:
                        continue
                    seen.add(k)
                    errors.append({
                        'x': p[0], 'y': p[1], 'topic': group[0], 'table': group[1],
                        'tid_ligne': L['tid'], 'tid_autre': m['tid'],
                        'key_ligne': lk, 'key_autre': m['key'],
                        'type': ('INVALID_NODE : ligne non coupée au nœud'
                                 if on_vertex else
                                 'Nœud sur un segment (ligne non coupée, sommet manquant)'),
                    })
    return errors


def check_dangles(lines, spots, tol=0.0005):
    """Extrémités libres dans les tables *_Geometrie (contour non fermé).
    lines : comme check_nodes ; spots : {group: [(x, y), ...]} nœuds à tester
    (extrémités des lignes modifiées / supprimées). Degré 1 = extrémité libre."""
    errors = []
    by_group = {}
    for ln in lines:
        by_group.setdefault(ln['group'], []).append(ln)
    for group, pts in spots.items():
        if not group[1] or not group[1].endswith('_Geometrie'):
            continue
        ends = []
        for ln in by_group.get(group, []):
            pm = ln['parts']
            ends.append((pm[0][1][0], ln))
            ends.append((pm[-1][1][-1], ln))
        done = set()
        for p in pts:
            k = (round(p[0], 3), round(p[1], 3))
            if k in done:
                continue
            done.add(k)
            at = [ln for q, ln in ends if math.hypot(p[0] - q[0], p[1] - q[1]) <= tol]
            if len(at) == 1:
                errors.append({'x': p[0], 'y': p[1], 'topic': group[0], 'table': group[1],
                               'tid_ligne': at[0]['tid'], 'tid_autre': '',
                               'key_ligne': at[0]['key'], 'key_autre': None,
                               'type': 'Extrémité libre (contour non fermé)'})
    return errors
