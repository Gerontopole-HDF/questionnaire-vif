"""Lecture, nettoyage et recodage de l'export du questionnaire « Formations de demain ».

Aucune dépendance à Streamlit : ce module peut être testé seul.
"""

from __future__ import annotations

import csv
import io
import re

import pandas as pd

# Séparateur des réponses multiples : virgule NON suivie d'une espace
# (des modalités comme « Oui, mais ponctuellement » contiennent « , »).
MULTI_SEP = r",(?! )"

# ---------------------------------------------------------------------------
# Questions (repérées par leur numéro « N. » dans l'en-tête de l'export)
# type : single (choix unique), multi (choix multiples), text (texte libre)
# ---------------------------------------------------------------------------
QUESTIONS = {
    "Q1": dict(short="Type de structure", type="single", other=True),
    "Q2": dict(short="Département(s) d'intervention", type="multi"),
    "Q3": dict(short="Effectif (ETP)", type="single",
               order=["Moins de 10 salariés", "10 à 49 salariés", "50 à 99 salariés",
                      "100 à 249 salariés", "250 salariés ou plus"]),
    "Q4": dict(short="Fonction du répondant", type="single", other=True),
    "Q5": dict(short="Difficultés de recrutement (12 derniers mois)", type="single",
               order=["Oui, très importantes", "Oui, assez importantes", "Oui, mais ponctuellement",
                      "Non", "Non concerné / aucun recrutement"]),
    "Q6": dict(short="Métiers en difficulté de recrutement", type="multi", other=True),
    "Q7": dict(short="Raisons des difficultés de recrutement", type="multi", other=True),
    "Q8": dict(short="Adéquation des compétences des recrutés", type="single",
               order=["Tout à fait", "Plutôt oui", "Partiellement", "Plutôt non", "Pas du tout", "Ne sait pas"]),
    "Q9": dict(short="Domaines de compétences insuffisantes", type="multi", other=True),
    "Q10": dict(short="Public concerné par les lacunes", type="single",
                order=["Les nouveaux diplômés", "Les professionnels expérimentés", "Les deux",
                       "Cela dépend des compétences", "Ne sait pas"]),
    "Q11": dict(short="Évolution des besoins de recrutement à 3 ans", type="single",
                order=["Fortement augmenter", "Augmenter", "Rester globalement stables", "Diminuer",
                       "Je ne sais pas"]),
    "Q12": dict(short="Métiers à recruter davantage dans 3 ans", type="multi", other=True),
    "Q13": dict(short="Nouveaux métiers ou compétences émergents", type="single",
                order=["Oui", "Non", "Je ne sais pas"], other=True),
    "Q14": dict(short="Éléments prioritaires d'une formation", type="multi", other=True),
    "Q15": dict(short="Formats de formation adaptés", type="multi", other=True),
    "Q16": dict(short="Intérêt pour un répertoire régional des formations", type="single",
                order=["Oui, tout à fait", "Oui, probablement", "Non", "Je ne sais pas"]),
    "Q17": dict(short="Remarques libres", type="text"),
    "Q18": dict(short="Accepte d'être recontacté", type="single", order=["Oui", "Non"]),
}

# ---------------------------------------------------------------------------
# Recodages validés (proposition du 08/12/2026)
# ---------------------------------------------------------------------------
# Type de structure en 4 classes : seule variable de croisement
Q1_GROUPS = {
    "Établissement de santé / hôpital / clinique": "Sanitaire",
    "EHPAD": "EHPAD",
    "Service autonomie à domicile (SAD)": "Domicile (SAD)",
}
Q1_OTHER = "Autres médico-social et habitat"
# « Autre » précisé relevant du sanitaire (validé le 08/12/2026) : USLD, groupement de coopération sanitaire
Q1_OTHER_SANITAIRE = re.compile(
    r"\bUSLD\b|soins de longue dur[ée]e|coop[ée]ration sanitaire|\bGCS\b", re.I)
Q1G_ORDER = ["Sanitaire", "EHPAD", "Domicile (SAD)", Q1_OTHER]

# Libellés harmonisés entre Q6 (aujourd'hui) et Q12 (dans 3 ans)
METIER_CANON = {
    "Accompagnant(e) éducatif et social (AES)": "Accompagnant éducatif et social (AES)",
    "Accompagnant éducatif et social": "Accompagnant éducatif et social (AES)",
    "Métiers liés au numérique / à la télésanté": "Métiers du numérique / de la télésanté",
    "Métiers du numérique / de la télésanté": "Métiers du numérique / de la télésanté",
}
# Modalités « exclusives » ignorées quand d'autres modalités sont cochées
EXCLUSIVE = {
    "Q6": "Nous ne rencontrons pas de difficultés particulières",
    "Q12": "Je ne sais pas encore",
}
# Q16 : « Non » et « Non, pas particulièrement » regroupés
Q16_MERGE = {"Non, pas particulièrement": "Non"}

# Regroupements thématiques (familles) des questions à choix multiples
FAMILIES = {
    "Q7": {
        "Attractivité et pénurie": [
            "Nombre insuffisant de candidats", "Manque d'attractivité du métier / secteur",
            "Niveau de rémunération", "Conditions de travail / contraintes horaires",
            "Difficultés géographiques / mobilité", "Turn-over important"],
        "Qualification des candidats": [
            "Candidats ne disposant pas des diplômes / qualifications nécessaires",
            "Compétences des candidats insuffisamment adaptées aux besoins du poste",
            "Manque d'expérience professionnelle"],
        "Offre de formation": [
            "Offre de formation insuffisante sur le territoire",
            "Formations existantes insuffisamment adaptées à la réalité du terrain"],
    },
    "Q9": {
        "Clinique gériatrique": [
            "Maladies neurodégénératives / troubles cognitifs", "Santé mentale de la personne âgée",
            "Gestion des situations complexes", "Fin de vie / soins palliatifs",
            "Mobilité / prévention des chutes", "Connaissance du vieillissement et de ses conséquences"],
        "Autonomie et prévention": [
            "Prévention de la perte d'autonomie", "Accompagnement de la perte d'autonomie",
            "Prévention / promotion de la santé"],
        "Numérique": [
            "Intelligence artificielle et nouveaux outils numériques", "Outils numériques professionnels",
            "Télésanté / télémédecine"],
        "Organisation et travail en équipe": [
            "Travail en équipe / interdisciplinarité", "Management d'équipe", "Gestion de projet"],
    },
    "Q14": {
        "Ancrage terrain": [
            "Une forte dimension pratique / mise en situation",
            "Des périodes d'immersion en établissement / structure",
            "L'intervention de professionnels de terrain",
            "Une forte adéquation avec les besoins réels des employeurs"],
        "Contenus": [
            "Une meilleure connaissance des enjeux du vieillissement",
            "Le développement des compétences relationnelles / humaines",
            "L'intégration des innovations et nouvelles technologies",
            "Le développement des compétences numériques",
            "Une actualisation régulière des contenus"],
        "Modalités": [
            "Des formats courts et modulaires", "Une formation hybride (présentiel + distanciel)",
            "Une formation accessible à distance",
            "Une certification ou reconnaissance des compétences acquises",
            "Une approche interprofessionnelle"],
    },
    # Q15 : dimensions indépendantes, présentées en petits graphiques séparés
    "Q15": {
        "Mode d'enseignement": ["Présentiel", "Hybride", "Distanciel"],
        "Type de parcours": ["Formation initiale diplômante", "Formation continue", "Alternance"],
        "Découpage": ["Modules courts", "Micro-certifications / blocs de compétences"],
        "Interprofessionnalité": ["Interprofessionnel"],
    },
}
OTHER_FAMILY = "Autre"

# Réponses « vides » des champs libres (non, RAS, /, -…)
EMPTY_TEXT = re.compile(r"^\s*(non|ras|néant|neant|rien|aucun|/|-|\.|non concernée?)\s*\.?\s*$", re.I)

# ---------------------------------------------------------------------------
# Import et nettoyage
# ---------------------------------------------------------------------------
SEP = "|"
OTHER_SEPS = {";": "point-virgule ( ; )", ",": "virgule ( , )", "\t": "tabulation"}
SUBMISSION_COLS = {"sid", "heure de soumission", "heure de complétion", "heure de modification",
                   "brouillon", "adresse ip", "uid", "nom d'utilisateur"}
PERSONAL_NAME = re.compile(r"\b(nom|noms|pr[ée]noms?|e-?mails?|courriel|mail|t[ée]l[ée]phone|t[ée]l)\b", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
QNUM = re.compile(r"^\s*(\d+)\.\s")


class ImportError_(Exception):
    """Erreur d'import à afficher telle quelle à l'utilisateur."""


def decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ImportError_("Encodage du fichier non reconnu (attendu : UTF-8).")


def find_header(lines: list[str], sep: str) -> int | None:
    """Indice de la ligne d'en-tête : celle qui contient la question « 1. »."""
    for i, line in enumerate(lines[:30]):
        cells = next(csv.reader([line], delimiter=sep), [])
        if len(cells) >= 5 and any(QNUM.match(c) and QNUM.match(c).group(1) == "1" for c in cells):
            return i
    return None


def parse(raw: bytes) -> tuple[pd.DataFrame, dict[str, str], dict]:
    """Lit l'export, supprime les détails de soumission et toute colonne hors questions.

    Renvoie (données recodées, libellés complets des questions, rapport de nettoyage).
    """
    text = decode(raw)
    lines = text.splitlines()
    header = find_header(lines, SEP)
    if header is None:
        for sep, name in OTHER_SEPS.items():
            if find_header(lines, sep) is not None:
                raise ImportError_(
                    f"Le fichier utilise le séparateur {name} au lieu de la barre verticale ( | ). "
                    "Exportez à nouveau le questionnaire avec « | » comme séparateur."
                )
        raise ImportError_(
            "Format non reconnu : impossible de trouver la ligne d'en-tête des questions "
            "(« 1. Quel type de structure… »). Vérifiez qu'il s'agit bien de l'export du questionnaire "
            "avec « | » comme séparateur."
        )

    df = pd.read_csv(io.StringIO("\n".join(lines[header:])), sep=SEP, dtype=str,
                     keep_default_na=False, engine="python")
    df.columns = [str(c).strip() for c in df.columns]
    df = df.loc[:, [c != "" and not c.startswith("Unnamed") for c in df.columns]]
    report = {"brouillons": 0, "soumission": [], "personnelles": [], "autres": [], "emails_masques": 0}

    # 1) Brouillons : exclus avant la suppression des détails de soumission
    if "Brouillon" in df.columns:
        drafts = df["Brouillon"].str.strip() == "1"
        report["brouillons"] = int(drafts.sum())
        df = df[~drafts]

    # 2) Questions repérées par leur numéro ; « Si autre / Si oui » = colonne suivante
    cols = list(df.columns)
    qpos: dict[str, int] = {}
    for j, c in enumerate(cols):
        m = QNUM.match(c)
        if m and f"Q{m.group(1)}" in QUESTIONS and f"Q{m.group(1)}" not in qpos:
            qpos[f"Q{m.group(1)}"] = j
    missing = [q for q in QUESTIONS if q not in qpos]
    if len(missing) == len(QUESTIONS):
        raise ImportError_("Aucune question du questionnaire n'a été trouvée dans l'en-tête.")
    report["manquantes"] = missing

    used: set[int] = set()
    out = pd.DataFrame(index=df.index)
    labels: dict[str, str] = {}
    for qid, q in QUESTIONS.items():
        if qid not in qpos:
            out[qid] = ""
            labels[qid] = q["short"] + " (absente du fichier)"
            if q.get("other"):
                out[f"{qid}_autre"] = ""
            continue
        j = qpos[qid]
        used.add(j)
        labels[qid] = cols[j]
        out[qid] = df.iloc[:, j].str.strip()
        if q.get("other"):
            nxt = cols[j + 1] if j + 1 < len(cols) else ""
            if nxt.lower().startswith("si "):
                used.add(j + 1)
                out[f"{qid}_autre"] = df.iloc[:, j + 1].str.strip()
            else:
                out[f"{qid}_autre"] = ""

    # 3) Toutes les autres colonnes sont supprimées (détails de soumission, données
    #    personnelles, nom de structure…). Le rapport ne garde que leurs intitulés.
    first_q = min(qpos.values())
    for j, c in enumerate(cols):
        if j in used:
            continue
        base = re.sub(r"\.\d+$", "", c).strip().lower()
        if j < first_q or base in SUBMISSION_COLS:
            report["soumission"].append(c)
        elif PERSONAL_NAME.search(c) or df.iloc[:, j].str.contains("@", regex=False).any():
            report["personnelles"].append(c)
        else:
            report["autres"].append(c)

    # 4) Adresses e-mail saisies dans les réponses libres : masquées
    for c in out.columns:
        hits = out[c].str.contains(EMAIL, regex=True)
        if hits.any():
            report["emails_masques"] += int(hits.sum())
            out[c] = out[c].str.replace(EMAIL, "[e-mail supprimé]", regex=True)

    del df
    out = out.reset_index(drop=True)
    recode(out, report)
    return out, labels, report


# ---------------------------------------------------------------------------
# Recodages
# ---------------------------------------------------------------------------
def tokens(value: str) -> list[str]:
    return [t.strip() for t in re.split(MULTI_SEP, value) if t.strip()] if value else []


def join(items: list[str]) -> str:
    return ",".join(items)


def recode(d: pd.DataFrame, report: dict) -> None:
    """Applique les recodages validés (en place)."""
    # Type de structure en 4 classes
    d["Q1g"] = d["Q1"].map(lambda v: Q1_GROUPS.get(v, Q1_OTHER) if v else "")
    sanit = (d["Q1"] == "Autre") & d["Q1_autre"].str.contains(Q1_OTHER_SANITAIRE, regex=True)
    d.loc[sanit, "Q1g"] = "Sanitaire"
    report["autre_sanitaire"] = int(sanit.sum())

    # Département : un seul, ou « Plusieurs départements »
    def dept_group(v: str) -> str:
        t = tokens(v)
        return "" if not t else (t[0] if len(t) == 1 else "Plusieurs départements")
    d["Q2g"] = d["Q2"].map(dept_group)

    # Métiers : libellés harmonisés + modalité exclusive ignorée si d'autres sont cochées
    report["anomalies"] = {}
    for qid in ("Q6", "Q12"):
        excl = EXCLUSIVE[qid]
        fixed = 0

        def clean(v: str) -> str:
            nonlocal fixed
            t = [METIER_CANON.get(x, x) for x in tokens(v)]
            if excl in t and len(t) > 1:
                t = [x for x in t if x != excl]
                fixed += 1
            return join(list(dict.fromkeys(t)))
        d[qid] = d[qid].map(clean)
        report["anomalies"][qid] = fixed

    # Q16 : « Non, pas particulièrement » → « Non »
    d["Q16"] = d["Q16"].replace(Q16_MERGE)


def q1_mapping(d: pd.DataFrame) -> pd.DataFrame:
    """Correspondance catégorie regroupée → type de structure déclaré (Q1), avec effectifs.

    Les « Autre » sont détaillés selon qu'ils ont été reclassés ou non, sans reprendre le
    texte libre (qui peut contenir le nom d'une structure).
    """
    s = d.loc[d["Q1"] != ""]
    autre = s["Q1"] == "Autre"
    sanit = autre & (s["Q1g"] == "Sanitaire")
    label = s["Q1"].where(~autre, "Autre (non reclassé)")
    label = label.where(~sanit, "Autre précisé : USLD ou groupement de coopération sanitaire (GCS)")
    t = (pd.DataFrame({"Catégorie": s["Q1g"], "Type de structure déclaré (Q1)": label})
         .value_counts().rename("Répondants").reset_index())
    t["_c"] = t["Catégorie"].map({g: i for i, g in enumerate(Q1G_ORDER)})
    t["_a"] = t["Type de structure déclaré (Q1)"].str.startswith("Autre")
    return t.sort_values(["_c", "_a", "Répondants"], ascending=[True, True, False]).drop(columns=["_c", "_a"])


def family_of(qid: str, modality: str) -> str:
    for fam, items in FAMILIES.get(qid, {}).items():
        if modality in items:
            return fam
    return OTHER_FAMILY


# ---------------------------------------------------------------------------
# Calculs
# ---------------------------------------------------------------------------
def split_multi(s: pd.Series) -> pd.Series:
    """Une ligne par modalité cochée (index = répondant)."""
    s = s[s != ""]
    return s.str.split(MULTI_SEP, regex=True).explode().str.strip().loc[lambda x: x != ""]


def long(d: pd.DataFrame, qid: str) -> pd.Series:
    if qid in QUESTIONS and QUESTIONS[qid]["type"] == "multi":
        return split_multi(d[qid])
    return d.loc[d[qid] != "", qid]


def counts(d: pd.DataFrame, qid: str, base: int | None = None) -> tuple[pd.DataFrame, int]:
    """Effectifs et % des répondants à la question (ou d'une base imposée)."""
    q = QUESTIONS.get(qid, {})
    answered = int((d[qid] != "").sum())
    denom = base if base is not None else answered
    c = long(d, qid).value_counts().rename_axis("Modalité").reset_index(name="Effectif")
    c["%"] = (c["Effectif"] / denom * 100).round(1) if denom else 0.0
    if "order" in q:
        rank = {m: i for i, m in enumerate(q["order"])}
        c = c.sort_values("Modalité", key=lambda x: x.map(rank).fillna(99))
    elif qid == "Q1g":
        c = c.sort_values("Modalité", key=lambda x: x.map({m: i for i, m in enumerate(Q1G_ORDER)}))
    if qid in FAMILIES:
        c["Famille"] = c["Modalité"].map(lambda m: family_of(qid, m))
    return c.reset_index(drop=True), answered


def weighted_counts(d: pd.DataFrame, qid: str) -> pd.DataFrame:
    """Part de chaque modalité quand chaque répondant pèse 1 (1 / nb de modalités cochées)."""
    t = split_multi(d[qid])
    w = 1 / t.groupby(level=0).transform("size")
    c = w.groupby(t).sum().rename_axis("Modalité").reset_index(name="Poids")
    c["% pondéré"] = (c["Poids"] / c["Poids"].sum() * 100).round(1)
    return c


def family_share(d: pd.DataFrame, qid: str) -> pd.DataFrame:
    """% des répondants citant au moins une modalité de chaque famille."""
    t = split_multi(d[qid])
    answered = int((d[qid] != "").sum())
    fam = t.map(lambda m: family_of(qid, m))
    n = fam.reset_index().drop_duplicates().groupby(fam.name).size()
    out = n.rename_axis("Famille").reset_index(name="Répondants")
    out["%"] = (out["Répondants"] / answered * 100).round(1) if answered else 0.0
    order = list(FAMILIES[qid]) + [OTHER_FAMILY]
    return out.sort_values("Famille", key=lambda x: x.map({f: i for i, f in enumerate(order)})), answered


def crosstab(d: pd.DataFrame, qid: str, by: str = "Q1g") -> pd.DataFrame:
    """Effectif et % de chaque modalité de qid dans chaque groupe de by."""
    g = long(d, by).rename("Groupe")
    t = long(d, qid).rename("Modalité")
    group_n = d.loc[d[by] != ""].assign(_ok=d[qid] != "").query("_ok").groupby(by).size()
    m = g.to_frame().join(t, how="inner")
    tab = m.groupby(["Groupe", "Modalité"]).size().rename("Effectif").reset_index()
    tab["n"] = tab["Groupe"].map(group_n).astype(int)
    tab["%"] = (tab["Effectif"] / tab["n"] * 100).round(1)
    return tab


def dept_code(label: str) -> str | None:
    m = re.search(r"\((\d{2})\)", label)
    return m.group(1) if m else None
