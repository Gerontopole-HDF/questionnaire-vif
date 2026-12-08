# Questionnaire VIF – application d'analyse

Application Streamlit pour explorer les réponses au questionnaire « Formations de demain ».

## Lancer
```
pip install -r requirements.txt
streamlit run app.py
```
L'app s'ouvre sur http://localhost:8501. Aucune donnée n'est intégrée : il faut importer l'export CSV
du questionnaire (séparateur `|`) dans la barre latérale à chaque session.

## Fichiers
- `app.py` : interface et graphiques.
- `vif_data.py` : lecture, nettoyage, recodages et regroupements (testable sans Streamlit).
- `hdf_departements.geojson` : contours simplifiés des 5 départements des Hauts-de-France
  (source : france-geojson, Grégoire David, données IGN/Etalab), pour la carte.

## Confidentialité
Le dépôt ne contient aucune donnée : les fichiers CSV / Excel sont exclus par `.gitignore`.
En ligne (Streamlit Community Cloud), le fichier importé reste dans la mémoire de la session et
disparaît à sa fermeture.

## Déploiement (Streamlit Community Cloud)
Sur https://share.streamlit.io : *Create app* → dépôt GitHub, branche `main`, fichier `app.py`.

## Import et nettoyage
- La ligne d'en-tête est repérée automatiquement (question « 1. … ») : lignes de titre et colonnes
  « Détails de la soumission » (SID, heures, IP, UID, nom d'utilisateur) supprimées si présentes.
- Brouillons exclus (si la colonne Brouillon existe) avant la suppression de ces détails.
- Séparateur autre que `|` : message d'erreur explicite.
- Toute colonne hors questions est supprimée dès l'import : colonnes personnelles (nom, prénom, e-mail,
  téléphone, valeurs contenant « @ ») et nom de la structure. Les e-mails saisis dans les réponses libres sont masqués.
- Le fichier est traité en mémoire, il n'est ni mis en cache ni écrit sur disque.

## Recodages
- Type de structure en 4 classes (Sanitaire, EHPAD, Domicile (SAD), Autres médico-social et habitat) :
  seule variable de croisement. Les « Autre » précisés USLD ou groupement de coopération sanitaire
  (GCS) sont rangés en Sanitaire.
- Département : un seul département ou « Plusieurs départements ».
- Q6 / Q12 : libellés harmonisés ; « pas de difficultés » (Q6) et « je ne sais pas encore » (Q12) ignorés
  s'ils sont cochés avec des métiers.
- Q16 : « Non, pas particulièrement » regroupé avec « Non ».
- Familles thématiques pour Q7, Q9, Q14 et dimensions pour Q15 (voir `FAMILIES` dans `vif_data.py`).

## Règles de lecture
- Choix multiples : % des répondants à la question (le total dépasse 100 %).
- Groupes de moins de 10 répondants : effectifs affichés à la place des pourcentages.
