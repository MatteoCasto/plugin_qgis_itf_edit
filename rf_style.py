# -*- coding: utf-8 -*-
"""Symbologie des lignes « plan du registre foncier » (MO).

Générique : on ne regarde que le topic et la table. Si l'ITF contient des
tables de la mensuration officielle (MD.01, noms FR ou DE), leurs lignes sont
dessinées en noir avec l'épaisseur du plan RF. Tout le reste garde le style
par topic du plugin.

Épaisseurs en mm (approximations de l'instruction fédérale « Représentation
du plan du registre foncier ») : à ajuster ici au besoin.
"""
from qgis.core import QgsRuleBasedRenderer, QgsLineSymbol

BLACK = '0,0,0'

# (topic, table, épaisseur mm, libellé) — topic comparé par préfixe
RF_LINES = [
    # Biens-fonds / Liegenschaften
    ('Biens_fonds', 'Bien_fonds_Geometrie', 0.35, 'Limite de bien-fonds'),
    ('Biens_fonds', 'DDP_Geometrie', 0.25, 'Limite de DDP'),
    ('Biens_fonds', 'Mine_Geometrie', 0.25, 'Limite de mine'),
    ('Liegenschaften', 'Liegenschaft_Geometrie', 0.35, 'Limite de bien-fonds'),
    ('Liegenschaften', 'SelbstRecht_Geometrie', 0.25, 'Limite de DDP'),
    ('Liegenschaften', 'Bergwerk_Geometrie', 0.25, 'Limite de mine'),
    # Limites territoriales
    ('Limites_commune', 'Limite_commune_Geometrie', 0.50, 'Limite communale'),
    ('Limites_district', 'Partie_limite_district', 0.70, 'Limite de district'),
    ('Limites_canton', 'Partie_limite_canton', 0.90, 'Limite cantonale'),
    ('Limites_nationale', 'Partie_limite_nationale', 1.00, 'Frontière nationale'),
    ('Gemeindegrenzen', 'Gemeindegrenze_Geometrie', 0.50, 'Limite communale'),
    ('Bezirksgrenzen', 'Bezirksgrenzabschnitt', 0.70, 'Limite de district'),
    ('Kantonsgrenzen', 'Kantonsgrenzabschnitt', 0.90, 'Limite cantonale'),
    ('Landesgrenzen', 'Landesgrenzabschnitt', 1.00, 'Frontière nationale'),
    # Couverture du sol / Bodenbedeckung
    ('Couverture_du_sol', 'SurfaceCS_Geometrie', 0.13, 'Couverture du sol'),
    ('Bodenbedeckung', 'BoFlaeche_Geometrie', 0.13, 'Couverture du sol'),
    # Objets divers / Einzelobjekte
    ('Objets_divers', 'Element_surfacique_Geometrie', 0.13, 'Objet divers surfacique'),
    ('Objets_divers', 'Element_lineaire', 0.13, 'Objet divers linéaire'),
    ('Einzelobjekte', 'Flaechenelement_Geometrie', 0.13, 'Objet divers surfacique'),
    ('Einzelobjekte', 'Linienelement', 0.13, 'Objet divers linéaire'),
]


# Périmètres de mise à jour (toute table *_Perimetre / *_Perimeter, tout ITF)
PERIM_COLOR = '130,130,130'
PERIM_WIDTH = 0.26
PERIM_DASH = '2;1'          # traitillé : tiret;espace en mm
PERIM_EXPR = 'right("table", 10) IN (\'_Perimetre\', \'_Perimeter\')'


def is_perimeter(table):
    return bool(table) and (table.endswith('_Perimetre') or table.endswith('_Perimeter'))


def perimeter_rule():
    sym = QgsLineSymbol.createSimple({
        'color': PERIM_COLOR, 'width': str(PERIM_WIDTH), 'capstyle': 'flat',
        'use_custom_dash': '1', 'customdash': PERIM_DASH, 'customdash_unit': 'MM'})
    return QgsRuleBasedRenderer.Rule(sym, 0, 0, PERIM_EXPR, 'Périmètres de mise à jour')


def _q(t):
    return "'%s'" % t.replace("'", "''")


def rf_line_rules(root):
    """Ajoute à root une règle par table RF (seulement celles présentes, voir
    plugin). Retourne la liste des règles."""
    rules = []
    for topic, table, w, label in RF_LINES:
        expr = '"topic" LIKE %s AND "table" = %s' % (_q(topic + '%'), _q(table))
        sym = QgsLineSymbol.createSimple({'color': BLACK, 'width': str(w)})
        r = QgsRuleBasedRenderer.Rule(sym, 0, 0, expr, label)
        root.appendChild(r)
        rules.append(r)
    return rules


def rf_present(groups):
    """groups : ensemble de (topic, table) des lignes de l'ITF.
    Vrai si l'ITF contient au moins une table de lignes RF (= données MO)."""
    for topic, table, _, _ in RF_LINES:
        for t, tb in groups:
            if (t or '').startswith(topic) and tb == table:
                return True
    return False
