# -*- coding: utf-8 -*-
"""Lecture d'un modèle INTERLIS 1 (.ili) -> disposition des tables ITF.

But : savoir, pour chaque table de l'ITF, à quel attribut correspond chaque
valeur de la ligne OBJE, quelles valeurs sont des coordonnées et à quel
attribut correspond chaque polyligne (bloc STPT..ELIN).

Règles du format ITF (INTERLIS 1) utilisées :
  - ligne OBJE : TID puis les attributs dans l'ordre du modèle ;
    COORD2 = 2 valeurs, COORD3 = 3 valeurs ; AREA = coordonnée du
    centroïde (même dimension que les sommets) ; POLYLINE et SURFACE
    n'ont pas de valeur dans OBJE ; « @ » = non défini (une fois par valeur) ;
  - POLYLINE : bloc STPT..ELIN après OBJE, dans l'ordre des attributs ;
    polyligne non définie = ELIN seul ;
  - AREA / SURFACE d'un attribut A de la table T : table ITF « T_A »
    (OBJE TID [réf. vers T si SURFACE] [attributs LINEATTR] + 1 polyligne) ;
  - énumérations : code = rang de la valeur finale (0, 1, 2...) dans
    l'arbre, parcouru dans l'ordre.
Aucune dépendance QGIS ici (testable seul).
"""
import re

_TOKEN = re.compile(r'->|\.\.|"[^"]*"|[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*'
                    r'|-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?|\S')

HALIGN = ['Left', 'Center', 'Right']
VALIGN = ['Top', 'Cap', 'Half', 'Base', 'Bottom']
GEOM_LINES = ('POLYLINE', 'SURFACE', 'AREA')


class IliError(Exception):
    pass


class Type(object):
    """kind : 'coord' (dim), 'enum' (leaves), 'ref' (target), 'text' (maxlen),
    'polyline' / 'surface' / 'area' (vertex, lineattrs), 'domain' (name),
    'other' (texte du type)."""

    def __init__(self, kind, **kw):
        self.kind = kind
        self.dim = kw.get('dim')
        self.leaves = kw.get('leaves')
        self.target = kw.get('target')
        self.maxlen = kw.get('maxlen')
        self.vertex = kw.get('vertex')          # Type (coord ou domain)
        self.lineattrs = kw.get('lineattrs') or []
        self.name = kw.get('name')
        self.text = kw.get('text', '')


class Attr(object):
    def __init__(self, name, typ, optional):
        self.name = name
        self.type = typ
        self.optional = optional


class Table(object):
    def __init__(self, name):
        self.name = name
        self.attrs = []


class Topic(object):
    def __init__(self, name):
        self.name = name
        self.domains = {}
        self.tables = []


class Model(object):
    def __init__(self):
        self.name = None
        self.domains = {}
        self.topics = []


# ----------------------------------------------------------------------
# Analyse syntaxique (sous-ensemble INTERLIS 1 suffisant pour l'ITF)
# ----------------------------------------------------------------------
def _clean(text):
    text = re.sub(r'!!.*', '', text)                     # commentaires
    return re.sub(r'//.*?//', ' ', text, flags=re.S)     # contraintes / remarques


class _P(object):
    def __init__(self, text):
        self.t = _TOKEN.findall(_clean(text))
        self.i = 0

    def peek(self, k=0):
        j = self.i + k
        return self.t[j] if j < len(self.t) else None

    def next(self):
        if self.i >= len(self.t):
            raise IliError('fin de fichier inattendue')
        self.i += 1
        return self.t[self.i - 1]

    def expect(self, tok):
        got = self.next()
        if got != tok:
            raise IliError('« %s » attendu, « %s » trouvé (jeton %d)' % (tok, got, self.i))
        return got

    # ------------------------------------------------------------------
    def model(self):
        m = Model()
        while self.peek() is not None and self.peek() != 'MODEL':
            self.next()
        self.expect('MODEL')
        m.name = self.next()
        while True:
            tok = self.peek()
            if tok is None:
                raise IliError('END %s manquant' % m.name)
            if tok == 'DOMAIN':
                self.next()
                self.domains(m.domains)
            elif tok == 'TOPIC':
                m.topics.append(self.topic())
            elif tok == 'END':
                self.next()
                self.next()               # nom du modèle
                break
            else:
                self.next()
        return m

    def domains(self, into):
        # Nom = Type ;  (jusqu'au prochain mot-clé de section)
        while self.peek() not in (None, 'TOPIC', 'TABLE', 'END', 'DOMAIN', 'VIEW',
                                  'OPTIONAL'):
            name = self.next()
            self.expect('=')
            into[name] = self.type()
            self.expect(';')

    def topic(self):
        self.expect('TOPIC')
        t = Topic(self.next())
        self.expect('=')
        if self.peek() == 'DEPENDS':
            while self.next() != ';' and self.peek() not in ('TABLE', 'DOMAIN', 'OPTIONAL'):
                pass
        while True:
            tok = self.peek()
            if tok == 'DOMAIN':
                self.next()
                self.domains(t.domains)
            elif tok == 'OPTIONAL' and self.peek(1) == 'TABLE':
                self.next()
            elif tok == 'TABLE':
                t.tables.append(self.table())
            elif tok == 'VIEW':
                while self.next() != 'END':
                    pass
                self.next()
                if self.peek() == ';':
                    self.next()
            elif tok == 'END':
                self.next()
                self.next()               # nom du topic
                if self.peek() == '.':
                    self.next()
                return t
            elif tok is None:
                raise IliError('END %s manquant' % t.name)
            else:
                self.next()

    def table(self):
        self.expect('TABLE')
        tb = Table(self.next())
        self.expect('=')
        while self.peek() not in ('IDENT', 'NO', 'END'):
            tb.attrs.append(self.attr())
        # IDENT ... ; / NO IDENT  puis END Nom ;
        while not (self.peek() == 'END' and self.peek(1) == tb.name):
            self.next()
        self.next()
        self.next()
        if self.peek() == ';':
            self.next()
        return tb

    def attr(self):
        name = self.next()
        self.expect(':')
        opt = False
        if self.peek() == 'OPTIONAL':
            self.next()
            opt = True
        typ = self.type()
        self.expect(';')
        return Attr(name, typ, opt)

    def type(self):
        tok = self.peek()
        if tok == '(':
            return Type('enum', leaves=self.enum())
        if tok == '->':
            self.next()
            return Type('ref', target=self.next())
        if tok in ('COORD2', 'COORD3'):
            self.next()
            self._skip_to_end()
            return Type('coord', dim=int(tok[-1]))
        if tok == 'TEXT':
            self.next()
            self.expect('*')
            return Type('text', maxlen=int(self.next()))
        if tok == 'HALIGNMENT':
            self.next()
            return Type('enum', leaves=list(HALIGN))
        if tok == 'VALIGNMENT':
            self.next()
            return Type('enum', leaves=list(VALIGN))
        if tok == 'DIRECTED':
            self.next()
            tok = self.peek()
        if tok in GEOM_LINES:
            return self.geom()
        if tok in ('DATE', 'DIM1', 'DIM2', 'GRADS', 'DEGREES', 'RADIANS', '[',
                   'BOOLEAN', 'OPTIONAL'):
            return Type('other', text=' '.join(self._skip_to_end()))
        # référence à un domaine
        self.next()
        return Type('domain', name=tok)

    def _skip_to_end(self):
        """Avance jusqu'au ';' de fin de type (non consommé)."""
        out = []
        depth = 0
        while True:
            tok = self.peek()
            if tok is None:
                raise IliError('« ; » manquant')
            if depth == 0 and tok in (';', 'LINEATTR'):
                return out
            if tok in '([':
                depth += 1
            elif tok in ')]':
                depth -= 1
            out.append(self.next())

    def geom(self):
        kind = self.next().lower()
        vertex = None
        lineattrs = []
        depth = 0
        while True:
            tok = self.peek()
            if tok is None:
                raise IliError('« ; » manquant')
            if depth == 0 and tok == ';':
                break
            if depth == 0 and tok == 'VERTEX':
                self.next()
                vname = self.next()
                vertex = (Type('coord', dim=int(vname[-1])) if vname in ('COORD2', 'COORD3')
                          else Type('domain', name=vname))
                continue
            if depth == 0 and tok == 'LINEATTR':
                self.next()
                self.expect('=')
                while self.peek() != 'END':
                    lineattrs.append(self.attr())
                self.next()
                continue
            if tok in '([':
                depth += 1
            elif tok in ')]':
                depth -= 1
            self.next()
        return Type(kind, vertex=vertex, lineattrs=lineattrs)

    def enum(self, path=''):
        """( a, b (c, d), e ) -> feuilles ['a', 'b.c', 'b.d', 'e']"""
        self.expect('(')
        leaves = []
        while True:
            name = self.next()
            full = path + name
            if self.peek() == '(':
                leaves += self.enum(full + '.')
            else:
                leaves.append(full)
            sep = self.next()
            if sep == ')':
                return leaves
            if sep != ',':
                raise IliError('énumération : « , » ou « ) » attendu, « %s » trouvé' % sep)


def parse(text):
    return _P(text).model()


def read(path):
    with open(path, 'rb') as f:
        raw = f.read()
    for enc in ('utf-8', 'latin-1'):
        try:
            return parse(raw.decode(enc))
        except UnicodeDecodeError:
            continue


# ----------------------------------------------------------------------
# Disposition des tables ITF
# ----------------------------------------------------------------------
class Slot(object):
    """Une valeur (ou un groupe de valeurs) de la ligne OBJE après le TID.
    kind : 'coord' (n valeurs : x y [z]) ou 'value' (1 valeur)."""
    __slots__ = ('name', 'kind', 'n', 'pos', 'leaves', 'maxlen', 'ref', 'optional',
                 'centroid', 'typetext')

    def __init__(self, name, kind, n=1, pos=0, leaves=None, maxlen=None, ref=None,
                 optional=False, centroid=False, typetext=''):
        self.name = name
        self.kind = kind
        self.n = n
        self.pos = pos               # index de la 1re valeur (0 = 1re après le TID)
        self.leaves = leaves
        self.maxlen = maxlen
        self.ref = ref
        self.optional = optional
        self.centroid = centroid
        self.typetext = typetext


class Layout(object):
    """Disposition d'une table ITF."""

    def __init__(self, topic, table):
        self.topic = topic
        self.table = table
        self.slots = []          # dans l'ordre de la ligne OBJE
        self.polylines = []      # noms des attributs polylignes, dans l'ordre
        self.poly_opt = []       # polyligne OPTIONAL ?
        self.ntok = 0            # nombre de valeurs après le TID
        self.line_table = None   # 'area' / 'surface' si table T_A

    def add(self, slot):
        slot.pos = self.ntok
        self.ntok += slot.n
        self.slots.append(slot)

    def coords(self):
        return [s for s in self.slots if s.kind == 'coord']

    def values(self):
        return [s for s in self.slots if s.kind == 'value']

    def geometries(self):
        """[('point'|'line', nom attribut, optionnel)] : coordonnées (et
        centroïdes AREA) puis polylignes. La 1re géométrie obligatoire vient
        en tête : c'est la couche « principale » qui porte les attributs."""
        g = [('point', s.name, s.optional) for s in self.coords()]
        g += [('line', n, o) for n, o in zip(self.polylines, self.poly_opt)]
        mand = [x for x in g if not x[2]]
        if mand:
            g.remove(mand[0])
            g.insert(0, mand[0])
        return g

    def slot(self, name):
        for s in self.slots:
            if s.name == name:
                return s
        return None

    def slot_at(self, pos):
        """Slot qui contient la valeur n° pos (0 = 1re après le TID)."""
        for s in self.slots:
            if s.pos <= pos < s.pos + s.n:
                return s
        return None


def _resolve(t, topic, model, seen=None):
    seen = seen or set()
    while t is not None and t.kind == 'domain':
        if t.name in seen:
            raise IliError('domaine récursif : %s' % t.name)
        seen.add(t.name)
        nt = topic.domains.get(t.name) or model.domains.get(t.name)
        if nt is None:
            raise IliError('domaine inconnu : %s (topic %s)' % (t.name, topic.name))
        t = nt
    return t


def _slot_for(attr, topic, model, layout):
    t = _resolve(attr.type, topic, model)
    if t.kind == 'coord':
        layout.add(Slot(attr.name, 'coord', n=t.dim, optional=attr.optional))
    elif t.kind == 'area':
        v = _resolve(t.vertex, topic, model)
        layout.add(Slot(attr.name, 'coord', n=v.dim if v and v.kind == 'coord' else 2,
                        optional=attr.optional, centroid=True))
    elif t.kind == 'polyline':
        layout.polylines.append(attr.name)
        layout.poly_opt.append(attr.optional)
    elif t.kind == 'surface':
        pass                                   # tout dans la table T_A
    elif t.kind == 'enum':
        layout.add(Slot(attr.name, 'value', leaves=t.leaves, optional=attr.optional))
    elif t.kind == 'ref':
        layout.add(Slot(attr.name, 'value', ref=t.target, optional=attr.optional,
                        typetext='-> ' + t.target))
    elif t.kind == 'text':
        layout.add(Slot(attr.name, 'value', maxlen=t.maxlen, optional=attr.optional,
                        typetext='TEXT*%d' % t.maxlen))
    else:
        layout.add(Slot(attr.name, 'value', optional=attr.optional, typetext=t.text))


def layouts(model):
    """-> {(topic, table ITF): Layout}"""
    out = {}
    for tp in model.topics:
        for tb in tp.tables:
            lay = Layout(tp.name, tb.name)
            extra = []
            for a in tb.attrs:
                _slot_for(a, tp, model, lay)
                t = _resolve(a.type, tp, model)
                if t.kind in ('area', 'surface'):
                    extra.append((a, t))
            out[(tp.name, tb.name)] = lay
            for a, t in extra:
                ln = Layout(tp.name, '%s_%s' % (tb.name, a.name))
                ln.line_table = t.kind
                if t.kind == 'surface':
                    ln.add(Slot('_itf_ref_' + tb.name, 'value', ref=tb.name,
                                typetext='-> ' + tb.name))
                for la in t.lineattrs:
                    _slot_for(la, tp, model, ln)
                ln.polylines.append(a.name)
                ln.poly_opt.append(False)
                out[(tp.name, ln.table)] = ln
    return out
