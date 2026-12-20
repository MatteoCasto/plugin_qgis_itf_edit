# ITF Edit — résumé de passation (pour Claude Code)

## Contexte

- Plugin QGIS **ITF Edit**, par Mateo (ingénieur géomètre et développeur, État de Vaud / HEIG-VD).
- Usage : **outil pédagogique** pour un cours de techniciens géomètres. Il sert à explorer et modifier un fichier ITF INTERLIS 1 (MO vaudoise, modèle `MD01MOVDMN95V24`). La clarté pour les élèves prime.
- Le code source se trouve dans `D:\00_SCRIPTS\mo-projet_ren\itf_edit`. Ce dossier est relié au dossier de plugins de QGIS par une jonction, sans droits administrateur (le poste de l'État de Vaud n'a pas de droits élevés ; ne jamais exiger d'outil qui en demande) :
  ```cmd
  mklink /J "C:\Users\q4v3s7\AppData\Roaming\QGIS\QGIS3\profiles\default\python\plugins\itf_edit" "D:\00_SCRIPTS\mo-projet_ren\itf_edit"
  ```
  Après une modification du code, recharger avec *Plugin Reloader* ou redémarrer QGIS.
- QGIS minimum : 3.22.
- **Version actuelle : 1.7** (`itf_edit_v1.7_modele.zip`). Elle a été testée seulement hors QGIS, avec des couches simulées. **Elle n'a pas encore été testée dans QGIS.**

## Historique des décisions

1. **v1.5 (base)** : l'ITF est ouvert sans modèle dans 2 couches mémoire (toutes les lignes ensemble, tous les points ensemble), avec un champ brut `attributs`. L'enregistrement réécrit seulement les lignes modifiées. Le contrôle des nœuds (INVALID_NODE, extrémités libres) se fait avant écriture.
2. **Essais de symbologie « plan du registre foncier »**, puis **abandonnés** (« oublie tout ») :
   - lignes RF en noir avec leur épaisseur ;
   - périmètres de mise à jour en traitillé gris.

   Il en reste `rf_style.py` dans le dossier, mais **il n'est importé nulle part**. On peut le supprimer ou le réutiliser plus tard.
3. **v1.6** : tables sans géométrie dans un groupe « tables sans géométries », avec des champs génériques `v1..vN`.
4. **v1.7 (actuelle)**, demandée par Mateo :
   - **modèle `.ili` obligatoire** à l'ouverture : si on annule, rien ne s'ouvre ;
   - **un groupe par TOPIC, et une couche par TABLE** de l'ITF, avec ou sans géométrie, dans l'ordre du fichier et nommée exactement comme la table ;
   - **un champ par attribut du modèle** ;
   - **énumérations en liste de valeurs** (widget ValueMap) : on voit « 2 – cheville », mais l'ITF garde le code `2` ;
   - **`ligne_itf` toujours présent**, dans toutes les couches, dans le résumé, dans les messages d'erreur et dans la couche « Contrôle nœuds ».

## Fichiers

| Fichier | Rôle |
|---|---|
| `__init__.py` | `classFactory` → `ItfEditPlugin` |
| `metadata.txt` | version=1.7 |
| `ili1.py` | Lecture du modèle INTERLIS 1, sans QGIS (testable seul) |
| `itf_core.py` | Lecture et réécriture de l'ITF, contrôle des nœuds, sans QGIS (testable seul) |
| `plugin.py` | Partie QGIS : couches, collecte des modifications, résumé, enregistrement |
| `rf_style.py` | Inutilisé (reste d'une version abandonnée) |
| `icon.png` | Icône |

### `ili1.py`

- `read(path)` → `Model`. Analyse un sous-ensemble d'INTERLIS 1 :
  - éléments lus : MODEL, DOMAIN (au niveau du modèle et du topic), TOPIC, TABLE, attributs, OPTIONAL, `->` ;
  - types géométriques : COORD2/COORD3, POLYLINE/SURFACE/AREA avec VERTEX et LINEATTR ;
  - types simples : TEXT*n, HALIGNMENT/VALIGNMENT, énumérations imbriquées ;
  - les commentaires `!!` et les blocs `//...//` sont supprimés.
- `layouts(model)` → `{(topic, table ITF): Layout}`. Un Layout contient :
  - `slots` : les valeurs de la ligne OBJE après le TID. Chaque slot a `name`, `kind` ('coord'|'value'), `n`, `pos`, `leaves` (énumération), `maxlen`, `ref`, `optional`, `centroid` ;
  - `polylines` et `poly_opt` ;
  - `ntok` ;
  - `geometries()` : la 1re géométrie obligatoire vient en tête, c'est la couche « principale » ;
  - `slot(name)` et `slot_at(pos)`.

### Règles ITF utilisées

Toutes ont été vérifiées sur le fichier test de Mateo.

- **Ligne OBJE** : le TID, puis les attributs dans l'ordre du modèle.
  - COORD2 = 2 valeurs, COORD3 = 3 valeurs.
  - AREA = coordonnée du centroïde.
  - POLYLINE et SURFACE n'ont aucune valeur dans OBJE.
  - `@` = non défini, une fois par valeur (une coordonnée non définie s'écrit `@ @`).
- **POLYLINE** : un bloc `STPT/LIPT/ARCP…ELIN` après OBJE, dans l'ordre des attributs. Une polyligne non définie s'écrit avec un **`ELIN` seul**.
- **AREA ou SURFACE A dans la table T** : table ITF séparée `T_A`, contenant `OBJE TID [réf. vers T si SURFACE] [LINEATTR]` + 1 polyligne.
  - Exemples : `SurfaceCS_Geometrie`, `DDP_Geometrie` (avec réf.), `Mise_a_jourBF_Perimetre`.
  - Le champ de référence s'appelle `_itf_ref_<T>`.
- **Énumérations** : le code est le rang de la valeur finale dans l'arbre, parcouru en profondeur, en partant de 0. Le libellé est le chemin pointé, par exemple `revetement_dur.route_chemin`.
  - ⚠ Les extensions VD décalent les codes par rapport au modèle fédéral. Par exemple, `vigne` vaut 10 en VD et 9 au fédéral. Il faut donc toujours passer par le `.ili`.

### `itf_core.py`

- `ItfDoc(path, layouts=None)` garde le fichier ligne par ligne en latin-1, octet pour octet.
  - `blocks` (polylignes, avec `slot` et `attr`) et `points` (coordonnées OBJE, avec `attr` et `centroid`).
  - Avec un modèle, les coordonnées sont repérées par les slots. Sans modèle, elles sont devinées (paires dans les plages MN95/MN03).
  - `tables` : toutes les lignes TABL, y compris les tables vides ; `model` : la ligne MODL ; `mismatch` : les tables dont le nombre de valeurs ne correspond pas au modèle.
- `apply(new_blocks, new_points, delete, new_attrs)` remplace seulement les jetons ou blocs modifiés.
- `cascade()` : supprimer un objet supprime aussi les `Pos*`/`Symbole*` du même topic dont le 1er attribut est le TID supprimé.
- `check_attrs()` refuse : les lignes CONT, un mauvais nombre de valeurs, un caractère non latin-1.
- `check_nodes()` / `check_dangles()` : contrôle des nœuds par groupe (topic, table).

### `plugin.py` (v1.7)

- **Ouverture**
  - On choisit l'ITF, puis le `.ili`. Le plugin propose `<MODL>.ili` s'il le trouve à côté de l'ITF ou dans le dernier dossier utilisé (mémorisé dans QSettings).
  - Si le nom du modèle diffère de la ligne MODL, il demande confirmation.
- **Arbre des couches** : un groupe au nom du fichier, puis un groupe par topic (replié), puis les couches.
  - Table avec géométrie : couche de points ou de lignes (`CompoundCurve`, arcs conservés).
  - Une géométrie supplémentaire donne une couche secondaire `Table (Attribut)`, par exemple `PosImmeuble (Ligne_auxiliaire)` ou `Troncon_rue (Point_depart)`.
  - Table sans géométrie : couche `None`.
- **Propriétés de couche** : `itfedit/uid, source, ili, kind (point|line|table), table ("topic\ttable"), geom, main`.
- **Champs**
  - `tid` (lecture seule) ;
  - sur la couche principale seulement, un champ String par attribut, et `<attr>_z` pour COORD3 ;
  - `ligne_itf` (lecture seule) ;
  - `_rec` (ligne OBJE, interne, caché) et `_geo` (index point/bloc, ou -1, interne, caché).
  - L'infobulle d'en-tête (commentaire du champ) donne le type, l'énumération et OPTIONAL/obligatoire.
- **Style** : une couleur par topic (`TOPIC_STYLE`). Les centroïdes d'AREA sont en croix. La sélection est en orange.
- **`collect(layers, doc)`** est une fonction de module, testable avec des couches simulées.
  - Les suppressions sont calculées **par couche présente**. Retirer une couche du projet ne supprime donc rien.
  - Supprimer une entité, même dans une couche secondaire, supprime l'objet ITF entier.
  - Validation des attributs : espace interdit (il faut `_`), longueur TEXT*n, code d'énumération valide, attribut obligatoire non vide. Un champ vide est écrit `@`.
  - Les entités ajoutées sont ignorées : pas de création d'objet.
- **Enregistrement**
  - Un résumé avec les noms d'attributs, par exemple « Signe : 0 (borne) → 2 (cheville) », et les numéros de ligne ITF.
  - Le contrôle des nœuds.
  - L'écriture dans `<nom>_modif.itf`.
  - Puis le rechargement de toutes les couches depuis le nouveau fichier (`reload()` est indispensable pour l'accrochage de l'outil de sommets).

## Tests faits (hors QGIS, simulation)

- **Données de test** : ITF VD de Mateo `2352610651.itf`, d'environ 3,2 Mo (commune 235, Crassier, en MN95), avec `MD01MOVDMN95V24.ili`.
- **Correspondance au modèle**
  - Les 21 598 objets correspondent exactement au modèle, en nombre de valeurs comme en nombre de polylignes.
  - Les 174 tables ITF donnent 180 couches : 66 de points, 53 de lignes, 61 sans géométrie.
- **Scénario de modification** : changement d'énumération, déplacement d'un point, modification d'une ligne, suppression dans une table sans géométrie (avec cascade sur `Pos*`), couche vidée, couche retirée du projet, saisies invalides.
  - La différence avec l'original ne contient que les lignes attendues.
  - La relecture du fichier ne trouve plus aucun changement.

## À vérifier dans QGIS (priorité)

1. L'ouverture et l'arbre des groupes (`insertGroup`, `addGroup`, `addMapLayer(lyr, False)`).
2. Le widget ValueMap : le format de config `{'map': [{label: code}, ...]}` et l'affichage dans la table attributaire et le formulaire.
3. Les infobulles d'en-tête, données par le commentaire de `QgsField(name, type, typeName, len, prec, comment)`.
4. Le widget `Hidden` sur `_rec` et `_geo`.
5. L'accrochage et l'outil de sommets après un enregistrement.
6. Les performances avec environ 180 couches.

## Limites connues / pistes

- **Couche secondaire** : y supprimer une entité supprime tout l'objet. Il faudrait plutôt la mettre « non définie » (`ELIN` seul ou `@ @`).
- **Références** : les champs `-> Table` sont modifiables, mais ni contrôlés ni suivis lors des suppressions. Supprimer un `Immeuble` laisse ses `Bien_fonds` pointer vers un TID qui n'existe plus. Piste : ValueRelation et contrôle d'intégrité.
- **Tables hors modèle** : elles ne sont pas affichées et restent telles quelles dans le fichier ; un message le signale.
- **Objets non conformes au modèle** (`mismatch`) : ils sont affichés, mais leurs attributs ne sont pas modifiables.
- **Création d'objets** : non gérée.
- **Lignes CONT** : non gérées en édition.
- **Ordre de dessin** : il suit l'ordre du fichier, choisi pour le côté pédagogique, mais certaines couches en masquent d'autres.

## Autres données ITF de test (en ligne)

- **Soleure** : open data par commune, en DM01AVSO24 ou DM01AVCH24 (allemand).
  - `https://data.geo.so.ch?filter=ch.so.agi.av.dm01_so`
  - `…dm01_ch`
- **Liechtenstein** : jeu de test officiel `DM01AVFL41LV95`.
- **Fribourg** : `MD01MOCH24MN95F` (français), en extrait par plans ou par biens-fonds pour garder un petit fichier.
