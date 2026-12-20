# ITF Edit — plugin QGIS

ITF Edit ouvre un fichier **ITF INTERLIS 1** dans QGIS avec son modèle (`.ili`), pour l'explorer et le modifier. C'est un outil pédagogique, pensé pour la mensuration officielle (MO) vaudoise, modèle `MD01MOVDMN95V24`.

## Installation

1. Télécharger la dernière version : **[itf_edit.zip](https://github.com/MatteoCasto/plugin_qgis_itf_edit/releases/latest/download/itf_edit.zip)**.
2. Dans QGIS : *Extensions › Installer/Gérer les extensions › Installer depuis un ZIP*, choisir `itf_edit.zip`, puis *Installer l'extension*.
3. La barre d'outils ITF Edit apparaît, ainsi que le menu *Vecteur › ITF Edit*.

QGIS 3.22 ou plus récent. Pas besoin de droits administrateur.

Pour mettre à jour, on refait la même chose avec le nouveau zip. Les anciennes versions sont dans les [releases](https://github.com/MatteoCasto/plugin_qgis_itf_edit/releases).

## Utilisation

1. *Ouvrir un ITF + son modèle ILI* : choisir le fichier `.itf`, puis le modèle `.ili`. Le modèle est obligatoire. Celui de la MO vaudoise est inclus dans le plugin, dans le dossier `ilimodels`.
2. Le plugin crée un groupe par **topic** et une couche par **table** de l'ITF, nommée comme la table :
   - points, lignes (arcs conservés) ou table sans géométrie ;
   - un champ par attribut du modèle ; les énumérations s'affichent en clair (« 2 – cheville »), l'ITF garde le code ;
   - `tid` et `ligne_itf` (numéro de la ligne de l'objet dans le fichier) ;
   - le nombre d'entités est affiché à côté du nom ; les tables vides sont décochées ;
   - les périmètres de mise à jour (`Mise_a_jour…`) sont en traitillé.
3. Passer en mode édition pour modifier les géométries, les attributs ou supprimer des objets.
4. *Enregistrer l'ITF modifié…* : un résumé des modifications s'affiche, avec les numéros de ligne ITF, puis le contrôle des nœuds (INVALID_NODE, extrémités libres). Ce contrôle peut aussi être lancé seul, depuis le menu. Le résultat est écrit dans `<nom>_modif.itf` : seules les lignes modifiées sont réécrites, le reste est recopié tel quel.

### Limites

- Pas de création d'objets : les entités ajoutées sont ignorées.
- Supprimer une entité supprime tout l'objet ITF, même depuis une couche secondaire (par ex. `PosImmeuble (Ligne_auxiliaire)`). Les `Pos*` / `Symbole*` qui en dépendent sont supprimés aussi.
- Les références (`-> Table`) ne sont pas contrôlées.
- Les tables absentes du modèle ne sont pas affichées ; elles restent telles quelles dans le fichier.
- Les lignes `CONT` ne sont pas gérées en édition.

## Contenu

| Fichier | Rôle |
|---|---|
| `plugin.py` | Partie QGIS : couches, symbologie, collecte des modifications, enregistrement |
| `ili1.py` | Lecture du modèle INTERLIS 1 (sans QGIS) |
| `itf_core.py` | Lecture et réécriture de l'ITF, contrôle des nœuds (sans QGIS) |
| `rf_style.py` | Symbologie « plan du registre foncier » (non utilisée pour l'instant) |
| `ilimodels/` | Modèles INTERLIS fournis avec le plugin |

## Développement

Pour que QGIS charge le plugin directement depuis le dépôt, créer une jonction (sans droits administrateur) :

```cmd
mklink /J "%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\itf_edit" "C:\chemin\vers\plugin_qgis_itf_edit"
```

Après une modification, recharger avec l'extension *Plugin Reloader*, puis rouvrir l'ITF.

### Publier une version

```sh
git tag v1.9
git push origin v1.9
```

Le workflow [`release.yml`](.github/workflows/release.yml) construit `itf_edit.zip` (un dossier `itf_edit/` avec le plugin, sans `tools/` ni `.github/`), met la version du tag dans `metadata.txt` et publie une release. Le lien *latest* ci-dessus pointe alors sur cette version.
