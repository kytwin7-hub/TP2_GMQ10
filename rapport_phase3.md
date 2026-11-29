# Phase 3 — Préparation et validation méthodologique

Ce rapport ne contient **aucun volume final**. Il documente les données
préparées, les contrôles d'alignement et les hypothèses restantes.

## 1. Validation de la limite des Nations

- **Couche utilisée** : Arrondissement_-5179909302249146713.gpkg / arrondissement — *information*
  - La limite est identifiée par ses attributs, pas par sa taille.
- **Nombre d'entités** : 8 — *information*
- **SCR déclaré** : EPSG:3857 — *conforme*
- **Géométries vides** : 0 — *conforme*
- **Géométries invalides** : 0 — *conforme*
- **Unicité des arrondissements** : 4 couples uniques, effectifs [2, 2, 2, 2] — *conforme*
  - Doublons attendus dans le fichier source.
- **Correspondance NUMERO/NOM** : 1 = Arrondissement de Brompton–Rock Forest–Saint-Élie–Deauville | 2 = Arrondissement de Fleurimont | 3 = Arrondissement de Lennoxville | 4 = Arrondissement des Nations — *information*
- **NUMERO associé à Nations** : 4 — *conforme*
- **Sélection NUMERO=4 ET NOM contient Nations** : 2 — *conforme*
- **Surface planimétrique (EPSG:3979)** : 60.699 km² — *conforme*
  - Écart accepté : 0,05 km².
- **Emprise (EPSG:3979)** : 1789932, -80429 → 1799984, -69513 — *information*

## 2. Alignement des bâtiments sur le DEM

| Version | SCR | Entités | Dans la zone | H médian (m) | Distance adresse médiane (m) | < 10 m | Verdict |
|---|---|---:|---:|---:|---:|---:|---|
| buildings_sherbrooke.gpkg | EPSG:32619 | 44889 | 14970.0 | 6.81 | 0.0 | 87.8 | aligné (recommandé) |
| buildings_a.gpkg | EPSG:32619 | 45395 | 22914.0 | 2.08 | 10.33 | 49.0 | décalé (H trop faible sur les empreintes) |
| buildings_b.gpkg | EPSG:32619 | 59255 | 0.0 | nan | nan | nan | inutilisable (hors zone d'étude) |
| buildings_c.gpkg | EPSG:32619 | 59255 | 22914.0 | 2.08 | 10.33 | 49.0 | décalé (H trop faible sur les empreintes) |
| buildings_d.gpkg | absent | 59255 | nan | nan | nan | nan | inutilisable (SCR absent) |

## 2 bis. Décalage des rasters Landcover et NDVI

| Couche | SCR source | Même SCR que le DEM | Résolution (m) | Décalage X (m) | Décalage Y (m) | Méthode |
|---|---|---|---:|---:|---:|---|
| Landcover 2020 | EPSG:3979 | oui | 30.0 | -12.0 | +2.0 | plus proche voisin (aucune moyenne) |
| NDVI 2020 (ndvi_b) | EPSG:32619 | non | 30.0 |  |  | plus proche voisin (aucune moyenne) |

Le Landcover 2020 (même SCR que le DEM) est décalé de 12 m vers l'ouest et de 2 m vers le nord. Il est rééchantillonné à 2 m par plus proche voisin : aucune moyenne de codes de classe n'est faite. L'incertitude de position reste de l'ordre de la demi-maille source (15 m pour 30 m).

Le NDVI est en UTM 19N : son décalage d'origine XY n'est pas comparable à celui du DEM. Il est simplement reprojeté sur la grille du DEM par plus proche voisin.

## 3. Comparaison des seuils de hauteur

| Seuil | Pixels finaux | Surface planimétrique (km²) | Surface géodésique (km²) | H médian (m) | H p90 (m) | NDVI médian |
|---|---:|---:|---:|---:|---:|---:|
| H > 2 m | 8,225,744 | 32.90 | 31.90 | 11.69 | 19.88 | 0.841 |
| H > 3 m | 7,620,937 | 30.48 | 29.56 | 12.44 | 20.09 | 0.849 |

Bande retirée entre 2 et 3 m : **2.42 km²**, 604,807 pixels, H médian 2.48 m, NDVI médian 0.643.

**Recommandation provisoire : H > 3 m.**

Environ 70 % de la bande 2–3 m se trouve dans la classe 17 (zone bâtie) avec un NDVI plus faible : il s'agit probablement d'objets bas, d'arbustes ou d'artefacts de bord de bâtiment. Le seuil 3 m réduit ces faux positifs. Le seuil 2 m reste la borne inclusive (arbustes) et doit être conservé en analyse de sensibilité. Ce choix reste une recommandation, pas une vérité terrain.

## 4. Surfaces et distorsion du SCR

- **Surface du pixel (nominale)** : 4.0 m² — Valeur utilisée par défaut dans les SIG ; ne tient pas compte de la distorsion.
- **Surface du pixel (géodésique)** : 3.8784 m² — Calcul sur l'ellipsoïde GRS80, sans choisir de facteur correctif.
- **Facteur d'échelle surfacique (centroïde)** : 1.03135 sans unité — 1,031 signifie que la surface planimétrique est ~3,1 % plus grande.
- **Facteur d'échelle surfacique (min/max des coins)** : 1.03077 – 1.03194 sans unité — Variation spatiale faible mais non nulle sur l'emprise.
- **Surface des Nations (planimétrique)** : 60.699 km² — Valeur utilisée pour les comptages de pixels.
- **Surface des Nations (géodésique)** : 58.855 km² — Surface vraie de référence.
- **Surface des Nations (UTM 19N)** : 58.884 km² — Contrôle indépendant, proche de la valeur géodésique.
- **Rectangle du DEM (planimétrique)** : 109.77 km² — Inclut les pixels NoData.
- **Rectangle du DEM (géodésique)** : 106.432 km² — Sert au calcul de la surface géodésique du pixel.

Le pixel nominal de 4 m² surestime la surface réelle d'environ 3,1 %. La valeur géodésique (≈ 3,878 m²) est fournie à titre de comparaison ; **aucun facteur n'est imposé** dans cette phase.

## 5. Landcover et NDVI

11 classes de Landcover sont présentes. La légende officielle est absente : les classes ne sont pas interprétées comme une vérité. Le détail (surfaces, hauteurs, NDVI) est dans `classes_landcover.csv`.

Aucun seuil NDVI n'est adopté. Le tableau `sensibilite_ndvi.csv` montre l'effet de seuils de 0,0 à 0,5, à titre de documentation.

## 6. Hypothèses non vérifiées

- **H1** (Élevé) : Légende du Landcover absente des métadonnées du fichier : les classes sont interprétées d'après la légende NALCMS 2020 (1 = forêt de conifères, 5 = forêt feuillue, 6 = forêt mixte, 8 = arbustaie, 10 = prairie, 14 = milieu humide, 15 = terres cultivées, 16 = terre nue, 17 = bâti, 18 = eau).
- **H2** (Moyen) : La classe 18 est traitée comme de l'eau et exclue du masque.
- **H3** (Moyen) : ndvi_b correspond au NDVI Landsat 2020.
- **H4** (Élevé) : Aucun seuil NDVI n'est adopté : la sensibilité est documentée de 0,0 à 0,5 mais le choix reste à valider.
- **H5** (Élevé) : Les dates d'acquisition du DEM/DSM/DTM sont inconnues.
- **H6** (Moyen) : La date du Landcover 2020 est supposée d'après le nom du fichier.
- **H7** (Moyen) : Le datum vertical est inconnu ; H = DSM - DTM annule un biais constant mais pas une éventuelle différence de datum.
- **H8** (Élevé) : H > 2 m et H > 3 m sont des proxys de hauteur de végétation, non validés sur le terrain.
- **H9** (Élevé) : La correction surfacique n'est pas tranchée : 4 m² nominal et 3,878 m² géodésique sont présentés côte à côte.
- **H10** (Moyen) : Les empreintes de bâtiments sont exclues sans buffer ; des artefacts de bord (2-3 m) peuvent subsister.
- **H11** (Moyen) : Le Landcover 30 m et le NDVI 30 m sont rééchantillonnés à 2 m par plus proche voisin : l'incertitude de position reste de l'ordre de la maille source.
- **H12** (Élevé) : Aucune distinction arbre / arbuste / objet urbain n'est faite.
- **H13** (Moyen) : Les hauteurs extrêmes (max ≈ 93,7 m) ne sont pas écrêtées.
- **H14** (Élevé) : Le masque n'a pas été validé visuellement ni sur le terrain.

## 7. Fichiers produits

Rapports CSV : `validation_limite.csv`, `alignement_batiments.csv`, `decalage_rasters.csv`, `comparaison_seuils.csv`, `bande_2_3m.csv`, `classes_landcover.csv`, `sensibilite_ndvi.csv`, `surfaces_distorsion.csv`, `hypotheses_non_verifiees.csv`.

Données préparées : `nations_limite_3979.gpkg`, `hauteur_H_2m.tif`, `landcover_2020_2m.tif`, `ndvi_b_2m.tif`, `batiments_empreintes_2m.tif`, `masque_vegetation_H2.tif`, `masque_vegetation_H3.tif`.

---

**Aucun volume n'a été calculé.** Validation de l'utilisateur requise avant le calcul final.