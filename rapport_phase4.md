# Phase 4 — Calcul du volume de végétation et agrégation 50 × 50 m

## 1. Objet et périmètre

Ce rapport présente une estimation du **volume de canopée** de
l'arrondissement des Nations, à Sherbrooke. Le volume est calculé
comme l'intégrale verticale de la hauteur `H = MNS − MNT` sur la
surface de chaque pixel, puis agrégé dans une grille régulière de
50 × 50 m en EPSG:3979.

**Ce n'est pas un volume de bois, ni une biomasse, ni un inventaire
terrain.** Le résultat dépend de la qualité du MNS, du MNT, des
empreintes de bâtiments et de la classification du Landcover.

Aucune donnée originale de `data/` n'a été modifiée. Les données
préparées de la phase 3 sont conservées dans `output/preparation/`.

## 2. Méthode principale

| Paramètre | Choix retenu |
|---|---|
| Hauteur | `H = MNS − MNT`, seuil **H > 3 m** |
| NDVI | **Aucun seuil** dans le scénario principal |
| Bâtiments | Exclusion des **empreintes réelles** uniquement, sans tampon |
| Eau | Exclusion provisoire de la **classe 18** (hypothèse) |
| Landcover NoData | **Exclusion** des pixels sans classification (code 0) |
| Surface | **Surface géodésique** calculée par ligne du DEM |
| Agrégation | Grille **50 × 50 m** en EPSG:3979, origine au coin du DEM |

Le volume d'un pixel est `V = H × surface_géodésique_du_pixel`.
La surface géodésique est calculée sur l'ellipsoïde GRS80 ; elle
remplace la surface nominale de 4 m², qui surestime la surface réelle
d'environ 3,0 %.

## 3. Résultats principaux

| Indicateur | Valeur | Unité |
|---|---:|---|
| Volume total (surface géodésique) | 365 926 696 | m³ |
| Volume total (surface nominale 4 m²) | 377 392 184 | m³ |
| Écart géodésique / nominal | -3,038 | % |
| Surface de végétation (géodésique) | 29,522 | km² |
| Surface de végétation (nominale) | 30,448 | km² |
| Surface valide du territoire | 60,699 | km² |
| Hauteur moyenne de la végétation | 12,395 | m |
| Hauteur médiane | 12,436 | m |
| Hauteur p90 | 20,093 | m |
| Hauteur p99 | 24,540 | m |
| Hauteur maximale | 93,683 | m |
| Pixels de végétation | 7 611 896 | pixels |
| Cellules de la grille | 44 238 | cellules |
| Cellules avec données | 24 717 | cellules |
| Cellules avec végétation | 23 433 | cellules |
| Cellules à volume nul | 1 284 | cellules |
| Cellules sans données | 19 521 | cellules |
| Cellules partielles | 872 | cellules |
| Part du volume dans les cellules partielles | 0,92 | % |
| Volume moyen par cellule avec végétation | 15 616 | m³ |
| Volume médian par cellule avec végétation | 10 021 | m³ |
| Volume maximal d'une cellule | 64 934 | m³ |
| Volume par hectare de végétation | 123 949,4 | m³/ha |
| Volume par hectare de territoire valide | 60 285,4 | m³/ha |
| Surface exclue : bâtiments | 4,020 | km² |
| Surface exclue : eau (classe 18) | 1,669 | km² |
| Surface sans classification | 0,131 | km² |

## 4. Scénarios de sensibilité

| Scénario | Pixels | Surface utilisée (km²) | Volume utilisé (m³) | Écart vs principal |
|---|---:|---:|---:|---:|
| Principal — H > 3 m, surface géodésique | 7 611 896 | 29,522 | 365 926 696 | +0,00 % |
| Sensibilité — H > 2 m | 8 215 881 | 31,865 | 371 747 955 | +1,59 % |
| Sensibilité — NDVI > 0,2 | 7 426 343 | 28,803 | 359 096 242 | -1,87 % |
| Sensibilité — NDVI > 0,4 | 7 158 984 | 27,766 | 350 604 451 | -4,19 % |
| Sensibilité — tampon bâtiments 1 m | 7 456 953 | 28,921 | 361 984 930 | -1,08 % |
| Sensibilité — tampon bâtiments 2 m | 7 317 673 | 28,381 | 358 341 325 | -2,07 % |
| Sensibilité — surface nominale 4 m² | 7 611 896 | 30,448 | 377 392 184 | +3,13 % |

Les scénarios de sensibilité ne remplacent pas le scénario principal.
Ils montrent l'effet du seuil de hauteur, d'un seuil NDVI, d'un tampon
de bâtiments et du choix de surface.

## 5. Hauteurs extrêmes

Les hauteurs extrêmes n'ont **pas été écrêtées**. Le tableau suivant
documente leur fréquence et leur contribution au volume.

| Seuil | Pixels (tous) | Pixels (masque) | Volume (m³) | Part du volume | Zones (masque) | H max (m) |
|---|---:|---:|---:|---:|---:|---:|
| > 30 m | 3 586 | 1 704 | 216 607 | 0,0592 % | 229 | 93,68 |
| > 40 m | 238 | 72 | 14 959 | 0,0041 % | 18 | 93,68 |
| > 50 m | 35 | 35 | 8 790 | 0,0024 % | 7 | 93,68 |
| > 60 m | 18 | 18 | 5 158 | 0,0014 % | 2 | 93,68 |
| > 80 m | 6 | 6 | 2 008 | 0,0006 % | 2 | 93,68 |

229 zones dépassent 30 m dans le masque principal. Elles sont décrites dans `zones_hauteur_sup30.gpkg` (aire, hauteur maximale, classe dominante, NDVI médian, part de bâtiments). Ces zones peuvent correspondre à de grands arbres, à des structures non inventoriées ou à des artéfacts du MNS. Elles doivent être vérifiées sur orthophoto avant toute publication.

## 6. Contrôles de cohérence

| Contrôle | Valeur | Attendu | Statut |
|---|---|---|---|
| Pixels NoData de H | 12 267 639 | 12 267 639 | conforme |
| NoData de H transformés en zéro | 0 | 0 | conforme |
| Pixels NoData du NDVI bilinéaire | 4 212 294 | non nul (zones hors couverture) | information |
| Pixels sans classification (Landcover nodata = 0) | 32 796 | exclus du masque principal | conforme |
| Pixels d'empreintes de bâtiments | 1 006 217 | identique à la phase 3 | conforme |
| Pixels de bâtiments dans le masque principal | 0 | 0 | conforme |
| Pixels d'eau dans le masque principal | 0 | 0 | conforme |
| Pixels sans classification dans le masque principal | 0 | 0 | conforme |
| Hauteur minimale du masque principal | 3,000015 | > 3,000000 m | conforme |
| Somme des volumes par pixel (référence float64) | 365 926 695,969 | référence | information |
| Somme des volumes par cellule | 365 926 695,969 | 365 926 695,969 | conforme |
| Somme des volumes nominaux par cellule | 377 392 184,441 | 377 392 184,441 | conforme |
| Écart avec une surface géodésique 2D exacte | -0,0008 | |écart| < 0,01 % | conforme |
| Somme des pixels de végétation par cellule | 7 611 896 | 7 611 896 | conforme |
| Somme des pixels valides par cellule | 15 174 754 | 15 174 754 | conforme |
| Somme des surfaces de végétation par cellule | 29 522 263,882 | 29 522 263,882 | conforme |
| Somme des statuts de cellules | 44 238 | 44 238 | conforme |
| Volumes négatifs | 0 | 0 | conforme |
| Surface moyenne d'un pixel | 3,8784 | 3,87 – 3,89 m² | conforme |
| Surface valide géodésique | 58,8541 | ≈ 58,855 km² (phase 3) | conforme |
| Volume total du scénario principal | 365 926 696 | volume de canopée, pas de bois | information |
| Corrélation NDVI bilinéaire / plus proche voisin | 0,972 | proche de 1 | information |
| Pixels du masque avec H > 30 m | 1 704 | non écrêtés | information |

La somme des volumes par cellule correspond à la somme des volumes par pixel à la tolérance numérique près. Les pixels NoData ne sont jamais transformés en zéros : ils restent NaN dans les calculs et NULL dans la grille.

## 7. NDVI : plus proche voisin ou bilinéaire ?

Le NDVI est une donnée continue. Le rééchantillonnage bilinéaire a
été testé et comparé au plus proche voisin. Le Landcover, donnée
catégorielle, reste en plus proche voisin.

| Comparaison | Méthode | Pixels | Médiane | Corrélation | Écart médian |
|---|---|---:|---:|---:|---:|
| masque principal (H > 3 m) | plus proche voisin | 7 517 634 | 0,8488 | 1,0000 | +0,0000 |
| masque principal (H > 3 m) | bilinéaire | 7 517 634 | 0,8409 | 0,9720 | -0,0006 |
| tous pixels valides | plus proche voisin | 23 230 099 | 0,6994 | 1,0000 | +0,0000 |
| tous pixels valides | bilinéaire | 23 230 099 | 0,6837 | 0,9733 | -0,0002 |

Effet de la méthode de rééchantillonnage sur les scénarios NDVI :

| Méthode NDVI | Seuil | Pixels | Surface (km²) | Volume (m³) |
|---|---:|---:|---:|---:|
| plus proche voisin | > 0,2 | 7 401 769 | 28,707 | 358 239 214 |
| plus proche voisin | > 0,4 | 7 100 093 | 27,537 | 348 589 357 |
| bilinéaire | > 0,2 | 7 426 343 | 28,803 | 359 096 242 |
| bilinéaire | > 0,4 | 7 158 984 | 27,766 | 350 604 451 |

Le bilinéaire lisse le NDVI sans créer d'information. Les écarts les plus forts se situent aux bords de couverture, là où H est souvent nul. Le scénario principal n'utilise aucun seuil NDVI ; les scénarios NDVI > 0,2 et > 0,4 sont documentés séparément. Le choix de la méthode change le volume des scénarios NDVI de moins de 0,3 %, alors que le seuil lui-même change le volume de 1,9 % à 4,2 %.

## 8. Surfaces et unités

| Élément | Valeur | Unité |
|---|---:|---|
| Pixel nominal | 4 | m² |
| Pixel géodésique — minimum | 3,87675 | m² |
| Pixel géodésique — maximum | 3,88003 | m² |
| Pixel géodésique — moyenne | 3,87839 | m² |
| Rectangle du DEM — surface nominale | 109,770 | km² |
| Rectangle du DEM — surface géodésique | 106,432 | km² |
| Écart de la méthode par ligne | -0,000019 | % |
| Variation longitudinale maximale | 0,0151 | % |
| Surface valide — nominale | 60,699 | km² |
| Surface valide — géodésique | 58,854 | km² |
| Rapport géodésique / nominal | 0,969606 | sans unité |

La surface géodésique est calculée par ligne, au centroïde longitudinal du DEM. La variation longitudinale est inférieure à 0,05 %, très en dessous des autres incertitudes. Un contrôle indépendant, avec une surface variable selon la colonne (interpolation quadratique entre les bords et le centre de chaque ligne), donne un écart de volume inférieur à 0,001 % : l'approximation par ligne est donc négligeable. Les unités sont cohérentes : H en mètres, surface en mètres carrés, volume en mètres cubes.

## 9. Limites scientifiques

1. **Volume de canopée, pas de bois.** `H = MNS − MNT` mesure une
   surface au-dessus du sol ; le volume est une extrusion verticale.
   Il ne distingue pas tronc, branches, feuillage, arbuste, mobilier
   urbain ou structure non inventoriée.
2. **Pas de validation terrain.** Les seuils H > 2 m et H > 3 m ne
   sont pas validés par des mesures de hauteur sur le terrain.
3. **Légende du Landcover absente.** La classe 18 est traitée comme
   de l'eau par hypothèse. Le code 0 est le NoData déclaré ; il est
   exclu. Les autres classes ne sont pas interprétées comme une
   vérité thématique.
4. **Dates d'acquisition inconnues.** Le synchronisme entre MNS/MNT,
   Landcover 2020 et NDVI 2020 n'est pas prouvé par les métadonnées.
5. **Datum vertical inconnu.** `H = MNS − MNT` annule un biais
   constant, mais pas une éventuelle différence de datum vertical.
6. **Empreintes de bâtiments.** `buildings_sherbrooke` est la version
   la mieux alignée, mais des structures non inventoriées ou des
   débords peuvent subsister. Les tampons 1 m et 2 m montrent la
   sensibilité ; ils ne sont pas dans le scénario principal.
7. **Rééchantillonnage 30 m → 2 m.** Le Landcover et le NDVI gardent
   une incertitude de position de l'ordre de la demi-maille source
   (15 m). Le bilinéaire ne crée pas d'information supplémentaire.
8. **Surface géodésique par ligne.** La variation longitudinale est
   négligeable (< 0,05 %), mais la méthode reste une approximation
   de la surface exacte de chaque pixel.
9. **Hauteurs extrêmes non écrêtées.** Les valeurs > 30 m sont rares
   et contribuent peu au volume, mais elles ne sont pas validées.
   Elles peuvent être des arbres très hauts, des structures non
   inventoriées ou des artéfacts.
10. **Cellules partielles.** Les cellules de bord et les cellules
    avec NoData sont identifiées. Le volume n'est pas extrapolé aux
    parties non couvertes.
11. **Pas de correction de pente.** H est une hauteur verticale ;
    le volume n'est pas corrigé pour la surface topographique.
12. **Aucun seuil NDVI principal.** Les scénarios NDVI > 0,2 et
    > 0,4 sont indicatifs et dépendent de la méthode de
    rééchantillonnage.

## 10. Fichiers produits

Les fichiers sont dans `output/analyse/` :

- `rapport_phase4.md` — rapport méthodologique (ce document)
- `statistiques_generales.csv` — statistiques du scénario principal
- `comparaison_scenarios.csv` — scénarios de sensibilité
- `sensibilite_ndvi_methodes.csv` — effet de la méthode NDVI sur les seuils
- `comparaison_ndvi.csv` — comparaison plus proche voisin / bilinéaire
- `surfaces_pixels.csv` — surfaces nominales et géodésiques
- `hauteurs_extremes.csv` — fréquence et contribution des hauteurs extrêmes
- `verifications.csv` — contrôles de cohérence
- `resultats_grille_50m.csv` — tableau complet de la grille 50 m
- `grille_volume_50m.gpkg` — grille 50 m avec volume et statut
- `zones_hauteur_sup30.gpkg` — zones de hauteur > 30 m
- `hauteur_vegetale_retention_m.tif` — hauteur de la végétation retenue
- `volume_vegetal_par_pixel_m3.tif` — volume par pixel
- `masque_vegetation_principal.tif` — masque 1/0/255 du scénario principal
- `ndvi_b_2m_bilin.tif` — NDVI bilinéaire sur la grille du DEM
- `batiments_empreintes_tampon_1m.tif` — empreintes avec tampon de 1 m
- `batiments_empreintes_tampon_2m.tif` — empreintes avec tampon de 2 m
- `carte_volume_50m.png` — carte du volume par cellule
- `carte_volume_par_ha.png` — carte de la densité de volume

## 11. Conclusion et validation demandée

Le scénario principal estime un volume de canopée de **365 926 696 m³** sur **29,522 km²** de végétation retenue.

Avant de présenter ce résultat comme définitif, il reste à valider :

1. l'interprétation de la classe 18 comme eau ;
2. l'absence de seuil NDVI dans le scénario principal ;
3. le traitement des hauteurs > 30 m (aucun écrêtage) ;
4. l'usage de la surface géodésique plutôt que de 4 m² ;
5. la validation visuelle et, si possible, terrain du masque.

---

**Aucune donnée originale n'a été modifiée. Les données préparées
de la phase 3 sont conservées.**