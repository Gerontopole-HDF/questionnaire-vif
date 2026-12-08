"""Analyse des réponses au questionnaire « Formations de demain » (Projet VIF).

Lancement :  streamlit run app.py
Aucune donnée n'est intégrée à l'app : l'utilisateur importe l'export CSV à chaque session.
Le fichier est traité en mémoire ; les détails de soumission, les colonnes personnelles et le
nom des structures sont supprimés dès l'import, avant tout affichage.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import vif_data as V
from vif_data import QUESTIONS, FAMILIES, Q1G_ORDER

GEOJSON = Path(__file__).parent / "hdf_departements.geojson"
SMALL_N = 10  # en dessous : pas de pourcentage affiché pour un groupe
# Position des étiquettes de la carte quand le centre calculé tombe mal (forme du Nord)
LABEL_POS = {"59": (3.55, 50.25)}

# ---------------------------------------------------------------------------
# Palette
# ---------------------------------------------------------------------------
BLUE, BLUE_L = "#2E6E9E", "#8FB8DE"
RED, RED_L = "#B5473A", "#E8A59A"
GREY, GREY_L = "#9AA3AB", "#D5D9DD"
FAMILY_COLORS = ["#2E6E9E", "#E08E2B", "#4E9A6B", "#8E6BB0"]
OTHER_COLOR = "#B8BEC4"

ORDINAL_COLORS = {
    "Q5": [RED, RED_L, "#F3D3A6", BLUE_L, GREY_L],
    "Q13": [BLUE, GREY, GREY_L],
    "Q16": [BLUE, BLUE_L, RED_L, GREY_L],
    "Q10": [BLUE, "#4E9A6B", "#8E6BB0", "#E08E2B", GREY_L],
}
# Barres divergentes : (négatif du plus fort au plus faible, neutre, positif du plus faible au plus fort, à part)
DIVERGING = {
    "Q8": (["Pas du tout", "Plutôt non"], "Partiellement", ["Plutôt oui", "Tout à fait"], "Ne sait pas"),
    "Q11": (["Diminuer"], "Rester globalement stables", ["Augmenter", "Fortement augmenter"], "Je ne sais pas"),
}


def family_scale(qid: str) -> alt.Scale:
    fams = list(FAMILIES[qid]) + [V.OTHER_FAMILY]
    return alt.Scale(domain=fams, range=FAMILY_COLORS[: len(fams) - 1] + [OTHER_COLOR])


# ---------------------------------------------------------------------------
# Graphiques
# ---------------------------------------------------------------------------
def hbar(c: pd.DataFrame, qid: str | None = None, ordered: bool = False, label_limit: int = 300,
         value: str = "%", xtitle: str = "% des répondants à la question", legend: bool = True, xmax: float | None = None) -> alt.Chart:
    """Barres horizontales ; couleur par famille si la question en a."""
    sort = list(c["Modalité"]) if ordered else list(c.sort_values(value, ascending=False)["Modalité"])
    xmax = xmax or float(c[value].max() or 1) * 1.3
    legend = alt.Legend(orient="bottom", title=None, columns=2, labelLimit=260) if legend else None
    color = (alt.Color("Famille:N", scale=family_scale(qid), legend=legend)
             if qid in FAMILIES and "Famille" in c else alt.value(BLUE))
    base = alt.Chart(c).encode(
        y=alt.Y("Modalité:N", sort=sort, title=None,
                axis=alt.Axis(labelLimit=label_limit, labelOverlap=False, labelFontSize=12)),
        x=alt.X(f"{value}:Q", title=xtitle, scale=alt.Scale(domain=[0, xmax])),
        tooltip=[col for col in ["Modalité", "Famille", "Effectif", value] if col in c.columns],
    )
    label = ("datum.Effectif + ' (' + format(datum['%'], '.0f') + ' %)'" if "Effectif" in c
             else f"format(datum['{value}'], '.1f') + ' %'")
    bars = base.mark_bar(cornerRadiusEnd=3).encode(color=color)
    text = base.mark_text(align="left", dx=4, color="#333").encode(text="label:N").transform_calculate(label=label)
    return (bars + text).properties(height=alt.Step(26))


def stacked(d: pd.DataFrame, qid: str, by: str | None = None, height: int = 26) -> alt.Chart:
    """Barre(s) empilée(s) à 100 % dans l'ordre de l'échelle ; une ligne par groupe si `by`."""
    order = QUESTIONS[qid]["order"]
    colors = ORDINAL_COLORS.get(qid, [BLUE, BLUE_L, GREY, GREY_L, RED_L])[: len(order)]
    if by:
        tab = V.crosstab(d, qid, by)
    else:
        c, n = V.counts(d, qid)
        tab = c.assign(Groupe="Ensemble", n=n)
    tab["Ligne"] = tab["Groupe"] + " (n=" + tab["n"].astype(str) + ")"
    tab["rang"] = tab["Modalité"].map({m: i for i, m in enumerate(order)})
    # Petits groupes : effectif brut au lieu du %
    tab["txt"] = [(f"{p:.0f} %" if n >= SMALL_N else f"{e}") if p >= 7 else ""
                  for p, n, e in zip(tab["%"], tab["n"], tab["Effectif"])]
    rows = (sorted(tab["Ligne"].unique(), key=lambda x: next((i for i, g in enumerate(Q1G_ORDER) if x.startswith(g)), 99))
            if by else ["Ensemble (n=%d)" % tab["n"].iloc[0]])
    base = alt.Chart(tab).encode(
        y=alt.Y("Ligne:N", sort=rows, title=None, axis=alt.Axis(labelLimit=260, labelFontSize=12)),
        x=alt.X("sum(%):Q", stack="normalize", title=None, axis=alt.Axis(format="%")),
        order=alt.Order("rang:Q"),
    )
    bars = base.mark_bar().encode(
        color=alt.Color("Modalité:N", scale=alt.Scale(domain=order, range=colors),
                        legend=alt.Legend(orient="bottom", title=None, columns=3, labelLimit=260)),
        tooltip=["Groupe", "Modalité", "Effectif", "n", alt.Tooltip("%:Q", format=".1f")],
    )
    text = base.mark_text(color="#222", fontSize=11).encode(
        x=alt.X("sum(%):Q", stack="normalize", bandPosition=0.5), text="txt:N", detail="Modalité:N")
    return (bars + text).properties(height=alt.Step(height + 8 if by else height + 14))


def diverging(d: pd.DataFrame, qid: str, by: str | None = None) -> tuple[alt.Chart, pd.DataFrame]:
    """Barre divergente centrée sur la modalité neutre ; la modalité « ne sait pas » est mise à part."""
    neg, neutral, pos, aside = DIVERGING[qid]
    if by:
        tab = V.crosstab(d, qid, by)
    else:
        c, n = V.counts(d, qid)
        tab = c.assign(Groupe="Ensemble", n=n)
    rows, aside_rows = [], []
    for g, sub in tab.groupby("Groupe"):
        n = int(sub["n"].iloc[0])
        pct = dict(zip(sub["Modalité"], sub["%"]))
        eff = dict(zip(sub["Modalité"], sub["Effectif"]))
        label = f"{g} (n={n})"
        half = pct.get(neutral, 0) / 2
        x = -half
        for m in reversed(neg):  # du plus faible au plus fort, vers la gauche
            p = pct.get(m, 0)
            rows.append(dict(Ligne=label, Modalité=m, x=x - p, x2=x, p=p, e=eff.get(m, 0), n=n))
            x -= p
        rows.append(dict(Ligne=label, Modalité=neutral, x=-half, x2=half, p=pct.get(neutral, 0),
                         e=eff.get(neutral, 0), n=n))
        x = half
        for m in pos:
            p = pct.get(m, 0)
            rows.append(dict(Ligne=label, Modalité=m, x=x, x2=x + p, p=p, e=eff.get(m, 0), n=n))
            x += p
        aside_rows.append(dict(Groupe=g, n=n, **{aside: f"{eff.get(aside, 0)} ({pct.get(aside, 0):.0f} %)"}))
    f = pd.DataFrame(rows)
    f["mid"] = (f["x"] + f["x2"]) / 2
    f["txt"] = [(f"{p:.0f}" if n >= SMALL_N else f"{e}") if p >= 6 else "" for p, n, e in zip(f["p"], f["n"], f["e"])]
    domain = neg + [neutral] + pos
    colors = [RED, RED_L][-len(neg):] + [GREY_L] + [BLUE_L, BLUE][: len(pos)]
    order_rows = sorted(f["Ligne"].unique(), key=lambda x: next((i for i, g in enumerate(Q1G_ORDER) if x.startswith(g)), 99))
    lo, hi = min(f["x"].min() - 5, -10), max(f["x2"].max() + 5, 10)
    base = alt.Chart(f).encode(y=alt.Y("Ligne:N", sort=order_rows, title=None,
                                       axis=alt.Axis(labelLimit=260, labelFontSize=12)))
    bars = base.mark_bar().encode(
        x=alt.X("x:Q", title="% des répondants (gauche : négatif · droite : positif)",
                scale=alt.Scale(domain=[lo, hi]), axis=alt.Axis(labelExpr="abs(datum.value)")),
        x2="x2:Q",
        color=alt.Color("Modalité:N", scale=alt.Scale(domain=domain, range=colors),
                        legend=alt.Legend(orient="bottom", title=None)),
        tooltip=["Ligne", "Modalité", alt.Tooltip("e:Q", title="Effectif"), alt.Tooltip("p:Q", title="%", format=".1f")],
    )
    text = base.mark_text(fontSize=11, color="#222").encode(x="mid:Q", text="txt:N")
    rule = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color="#555").encode(x="x:Q")
    return (bars + rule + text).properties(height=alt.Step(34)), pd.DataFrame(aside_rows)


def dumbbell(d: pd.DataFrame) -> alt.Chart:
    """Métiers : en tension aujourd'hui (Q6) et à recruter dans 3 ans (Q12), en % de tous les répondants."""
    n = len(d)
    a, _ = V.counts(d, "Q6", base=n)
    b, _ = V.counts(d, "Q12", base=n)
    skip = {"Autre", V.EXCLUSIVE["Q6"], V.EXCLUSIVE["Q12"]}
    # Noms de champs sans apostrophe ni espace (contrainte Vega)
    m = a[["Modalité", "Effectif", "%"]].merge(b[["Modalité", "Effectif", "%"]], on="Modalité", how="outer",
                                               suffixes=("_now", "_fut")).fillna(0)
    m = m.rename(columns={"%_now": "p_now", "%_fut": "p_fut"})
    m = m[~m["Modalité"].isin(skip)].sort_values("p_fut", ascending=False)
    longf = pd.concat([
        m[["Modalité", "Effectif_now", "p_now"]].set_axis(["Modalité", "Effectif", "%"], axis=1)
        .assign(Horizon="Difficultés aujourd'hui (Q6)"),
        m[["Modalité", "Effectif_fut", "p_fut"]].set_axis(["Modalité", "Effectif", "%"], axis=1)
        .assign(Horizon="À recruter davantage dans 3 ans (Q12)"),
    ])
    sort = list(m["Modalité"])
    y = alt.Y("Modalité:N", sort=sort, title=None, axis=alt.Axis(labelLimit=300, labelFontSize=12))
    rule = alt.Chart(m).mark_rule(color="#BBB", strokeWidth=3).encode(
        y=y, x=alt.X("p_now:Q", title=f"% de l'ensemble des répondants (n={n})"), x2="p_fut:Q")
    pts = alt.Chart(longf).mark_circle(size=140, opacity=1).encode(
        y=y, x="%:Q",
        color=alt.Color("Horizon:N", scale=alt.Scale(range=[RED, BLUE]),
                        legend=alt.Legend(orient="bottom", title=None, labelLimit=300)),
        tooltip=["Modalité", "Horizon", "Effectif", alt.Tooltip("%:Q", format=".1f")],
    )
    return (rule + pts).properties(height=alt.Step(28))


def heatmap(d: pd.DataFrame, qid: str, by: str = "Q1g") -> alt.Chart:
    tab = V.crosstab(d, qid, by)
    tab["Groupe (n)"] = tab["Groupe"] + " (n=" + tab["n"].astype(str) + ")"
    tab["txt"] = [f"{p:.0f}" if n >= SMALL_N else f"{e}/{n}" for p, n, e in zip(tab["%"], tab["n"], tab["Effectif"])]
    cols = sorted(tab["Groupe (n)"].unique(), key=lambda x: next((i for i, g in enumerate(Q1G_ORDER) if x.startswith(g)), 99))
    order = V.counts(d, qid)[0]["Modalité"].tolist()
    base = alt.Chart(tab).encode(
        x=alt.X("Groupe (n):N", sort=cols, title=None, axis=alt.Axis(labelAngle=0, labelLimit=160, orient="top")),
        y=alt.Y("Modalité:N", sort=order, title=None, axis=alt.Axis(labelLimit=320, labelFontSize=12)),
    )
    rect = base.mark_rect().encode(
        color=alt.Color("%:Q", scale=alt.Scale(scheme="blues", domain=[0, 100]), title="% du groupe"),
        tooltip=["Groupe", "Modalité", "Effectif", "n", alt.Tooltip("%:Q", format=".1f")],
    )
    text = base.mark_text(fontSize=11).encode(
        text="txt:N", color=alt.condition("datum['%'] > 55", alt.value("white"), alt.value("#222")))
    return (rect + text).properties(height=alt.Step(28))


@st.cache_data
def load_geo() -> dict | None:
    return json.loads(GEOJSON.read_text(encoding="utf-8")) if GEOJSON.exists() else None


def dept_map(d: pd.DataFrame) -> alt.Chart | None:
    geo = load_geo()
    if geo is None:
        return None
    t = V.split_multi(d["Q2"])
    c = t.value_counts().rename_axis("Département").reset_index(name="n")
    c["code"] = c["Département"].map(V.dept_code)
    c["%"] = (c["n"] / len(d) * 100).round(0)
    feats = []
    for f in geo["features"]:
        code = f["properties"]["code"]
        row = c[c["code"] == code]
        n = int(row["n"].iloc[0]) if len(row) else 0
        pct = float(row["%"].iloc[0]) if len(row) else 0.0
        f = {**f, "properties": {**f["properties"], "n": n, "pct": pct}}
        feats.append(f)
    # Position des étiquettes : moyenne des sommets du plus grand polygone
    labels = []
    for f in feats:
        g = f["geometry"]
        rings = [g["coordinates"][0]] if g["type"] == "Polygon" else [p[0] for p in g["coordinates"]]
        ring = max(rings, key=len)
        lon = sum(p[0] for p in ring) / len(ring)
        lat = sum(p[1] for p in ring) / len(ring)
        p = f["properties"]
        lon, lat = LABEL_POS.get(p["code"], (lon, lat))
        dark = p["n"] > 0.6 * max(x["properties"]["n"] for x in feats)
        labels.append(dict(lon=lon, lat=lat, l1=p["nom"], l2=f"{p['n']} ({p['pct']:.0f} %)",
                           c="white" if dark else "#111"))
    lab = pd.DataFrame(labels)
    shapes = alt.Chart(alt.Data(values=feats)).mark_geoshape(stroke="white", strokeWidth=1.5).encode(
        color=alt.Color("properties.n:Q", title="Répondants", scale=alt.Scale(scheme="blues")),
        tooltip=[alt.Tooltip("properties.nom:N", title="Département"),
                 alt.Tooltip("properties.n:Q", title="Répondants"),
                 alt.Tooltip("properties.pct:Q", title="% des répondants")],
    )
    layers = [shapes]
    for col in ("white", "#111"):
        sub = lab[lab["c"] == col]
        if len(sub):
            layers.append(alt.Chart(sub).mark_text(fontSize=12, fontWeight="bold", dy=-7, color=col)
                          .encode(longitude="lon:Q", latitude="lat:Q", text="l1:N"))
            layers.append(alt.Chart(sub).mark_text(fontSize=11, dy=8, color=col)
                          .encode(longitude="lon:Q", latitude="lat:Q", text="l2:N"))
    return alt.layer(*layers).project("mercator").properties(height=430)


def show(chart: alt.Chart) -> None:
    st.altair_chart(chart, width="stretch")


def pct(mask: pd.Series) -> float:
    return float(mask.mean() * 100) if len(mask) else 0.0


def small_warning(n: int) -> None:
    if n < SMALL_N:
        st.warning(f"Seulement {n} répondant(s) avec les filtres actuels : les pourcentages sont très fragiles.")


def others(d: pd.DataFrame, qid: str, title: str = "Précisions « Autre »") -> None:
    col = f"{qid}_autre"
    if col in d:
        o = d.loc[d[col] != "", col]
        if len(o):
            with st.expander(f"{title} ({len(o)})"):
                st.dataframe(o.rename("Précision").to_frame(), hide_index=True, width="stretch")


def header(qid: str, n: int, note: str = "") -> None:
    st.markdown(f"**{qid} · {QUESTIONS[qid]['short']}**")
    label = re.sub(r"^(\d+)\.", lambda m: m.group(1) + r"\.", LABEL[qid])  # éviter qu'un « 1. » devienne une liste
    st.caption(f"{label} · {n} répondants" + (f" · {note}" if note else ""))


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------
st.set_page_config(page_title="Questionnaire VIF – Formations de demain", page_icon="📊", layout="wide")

with st.sidebar:
    st.header("Données")
    up = st.file_uploader("Importer l'export du questionnaire (CSV, séparateur |)", type=["csv", "txt"])

st.title("Questionnaire « Formations de demain »")
st.caption("Gérontopôle des Hauts-de-France · Projet VIF · analyse des réponses")

if up is None:
    st.info("Importez l'export CSV du questionnaire dans la barre latérale pour commencer.\n\n"
            "Le fichier n'est pas conservé : il faut l'importer à chaque session. Les détails de la soumission "
            "(SID, heures, adresse IP, utilisateur…), les colonnes de données personnelles (e-mails, noms) et le "
            "nom des structures sont supprimés dès l'import.")
    st.stop()

try:
    data, LABEL, report = V.parse(up.getvalue())
except V.ImportError_ as e:
    st.error(str(e))
    st.stop()
except Exception as e:  # fichier illisible
    st.error(f"Le fichier n'a pas pu être lu ({type(e).__name__}). Vérifiez qu'il s'agit bien de l'export "
             "du questionnaire, avec « | » comme séparateur.")
    st.stop()

with st.sidebar:
    st.caption(f"`{up.name}` · {len(data)} réponses")
    with st.expander("Nettoyage effectué à l'import"):
        removed_other = report["autres"]
        st.markdown(
            f"- Détails de la soumission supprimés : **{len(report['soumission'])}** colonne(s)\n"
            f"- Colonnes personnelles supprimées : **{len(report['personnelles'])}**"
            + (f" ({', '.join(report['personnelles'])})" if report["personnelles"] else "") + "\n"
            f"- Autres colonnes supprimées : **{len(removed_other)}**"
            + (f" ({', '.join(removed_other)})" if removed_other else "") + "\n"
            f"- Brouillons exclus : **{report['brouillons']}**\n"
            f"- E-mails masqués dans les réponses : **{report['emails_masques']}**\n"
            f"- Réponses contradictoires corrigées : **{sum(report['anomalies'].values())}** "
            "(« pas de difficultés » ou « je ne sais pas encore » cochés avec des métiers)"
        )
    if report["manquantes"]:
        st.warning("Questions absentes du fichier : " + ", ".join(report["manquantes"]))

# ---------------------------------------------------------------------------
# Filtres
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("Filtres")
    df = data.copy()
    sel = st.multiselect("Type de structure", [g for g in Q1G_ORDER if g in set(data["Q1g"])], key="f_Q1g")
    if sel:
        df = df[df["Q1g"].isin(sel)]
    depts = V.counts(data, "Q2")[0]["Modalité"].tolist()
    sel = st.multiselect("Département", depts, key="f_Q2",
                         help="Structures intervenant dans au moins un des départements choisis")
    if sel:
        hit = V.split_multi(df["Q2"]).isin(sel).groupby(level=0).any()
        df = df[df.index.isin(hit[hit].index)]
    sel = st.multiselect("Difficultés de recrutement", QUESTIONS["Q5"]["order"], key="f_Q5")
    if sel:
        df = df[df["Q5"].isin(sel)]
    st.metric("Réponses retenues", f"{len(df)} / {len(data)}")

if df.empty:
    st.warning("Aucune réponse ne correspond aux filtres sélectionnés.")
    st.stop()

N = len(df)
small_warning(N)

tabs = st.tabs(["Vue d'ensemble", "Profil", "Recrutement", "Compétences", "Formation", "Verbatims", "Données"])

# ---------------------------------------------------------------------------
# Vue d'ensemble
# ---------------------------------------------------------------------------
with tabs[0]:
    # Composition de l'échantillon (sur l'ensemble du fichier importé)
    top_dept = data["Q2g"].value_counts()
    comp = [
        f"{top_dept.iloc[0] / len(data) * 100:.0f} % interviennent uniquement dans le {top_dept.index[0]}",
        f"{pct(data['Q1g'] == 'Sanitaire'):.0f} % sont des établissements de santé",
        f"{pct(data['Q3'] == '250 salariés ou plus'):.0f} % comptent 250 salariés ou plus",
        f"{pct(data['Q4'].str.startswith('Direction')):.0f} % des répondants sont en poste de direction",
    ]
    st.info("**Échantillon non représentatif, à lire avec prudence.** " + " · ".join(comp) + ". "
            "Aucun redressement n'est possible faute de données de référence sur la population cible.")

    k = st.columns(4)
    with k[0]:
        st.metric("Difficultés de recrutement",
                  f"{pct(df['Q5'].isin(['Oui, très importantes', 'Oui, assez importantes'])):.0f} %")
        st.caption(f"importantes ou très importantes · {pct(df['Q5'].str.startswith('Oui')):.0f} % en comptant "
                   "les difficultés ponctuelles (Q5)")
    with k[1]:
        st.metric("Besoins en hausse à 3 ans", f"{pct(df['Q11'].str.contains('ugmenter')):.0f} %")
        st.caption(f"dont {pct(df['Q11'] == 'Fortement augmenter'):.0f} % en forte hausse (Q11)")
    with k[2]:
        st.metric("Compétences des recrutés adaptées",
                  f"{pct(df['Q8'].isin(['Tout à fait', 'Plutôt oui'])):.0f} %")
        st.caption(f"{pct(df['Q8'] == 'Partiellement'):.0f} % « partiellement » (Q8)")
    with k[3]:
        st.metric("Intérêt pour un répertoire régional", f"{pct(df['Q16'].str.startswith('Oui')):.0f} %")
        st.caption(f"dont {pct(df['Q16'] == 'Oui, tout à fait'):.0f} % « tout à fait » (Q16)")

    st.subheader("Métiers : tensions aujourd'hui et besoins dans 3 ans")
    show(dumbbell(df))

    a, b = st.columns(2)
    with a:
        st.subheader("Pourquoi ces difficultés ?")
        fam, n7 = V.family_share(df, "Q7")
        st.caption(f"Q7 · % des {n7} structures en difficulté citant au moins une raison de chaque famille")
        if n7:
            show(hbar(fam.rename(columns={"Famille": "Modalité", "Répondants": "Effectif"})
                      .assign(Famille=lambda x: x["Modalité"]), "Q7", ordered=True, label_limit=220, legend=False))
    with b:
        st.subheader("Où manquent les compétences ?")
        c, n9 = V.counts(df, "Q9")
        st.caption(f"Q9 · 8 domaines les plus cités · {n9} répondants")
        show(hbar(c.head(8), "Q9", label_limit=260))

    st.subheader("Ce qu'une formation devrait privilégier")
    c, n14 = V.counts(df, "Q14")
    st.caption(f"Q14 · 8 éléments les plus cités · {n14} répondants")
    show(hbar(c.head(8), "Q14", label_limit=380))

# ---------------------------------------------------------------------------
# Profil
# ---------------------------------------------------------------------------
with tabs[1]:
    a, b = st.columns(2)
    with a:
        c, n = V.counts(df, "Q1")
        header("Q1", n)
        show(hbar(c, label_limit=240))
        g, _ = V.counts(df, "Q1g")
        st.caption("Regroupement utilisé pour les filtres et les croisements : "
                   + " · ".join(f"{m} ({e})" for m, e in zip(g["Modalité"], g["Effectif"])))
        others(df, "Q1")
    with b:
        st.markdown("**Q2 · Départements d'intervention**")
        multi = int((df["Q2g"] == "Plusieurs départements").sum())
        st.caption(f"Nombre de structures intervenant dans chaque département · {N} répondants"
                   + (f" · {multi} interviennent dans plusieurs départements" if multi else ""))
        m = dept_map(df)
        if m is not None:
            show(m)
        else:
            show(hbar(V.counts(df, "Q2")[0]))
    a, b = st.columns(2)
    with a:
        c, n = V.counts(df, "Q3")
        header("Q3", n, "description seulement : recoupe fortement le type de structure")
        show(hbar(c, ordered=True, label_limit=200))
    with b:
        c, n = V.counts(df, "Q4")
        header("Q4", n)
        show(hbar(c, label_limit=260))
        others(df, "Q4")
    st.caption(f"Q18 · {pct(df['Q18'] == 'Oui'):.0f} % des répondants acceptent d'être recontactés par le Gérontopôle.")

# ---------------------------------------------------------------------------
# Recrutement
# ---------------------------------------------------------------------------
with tabs[2]:
    header("Q5", N)
    show(stacked(df, "Q5"))
    show(stacked(df, "Q5", by="Q1g"))
    st.caption(f"Selon le type de structure. Pour les groupes de moins de {SMALL_N} répondants, "
               "les segments indiquent l'effectif et non le pourcentage.")

    st.divider()
    st.markdown("**Q6 · Q12 · Métiers en tension aujourd'hui et à recruter dans 3 ans**")
    st.caption("Les deux questions sont rapportées à l'ensemble des répondants pour être comparables "
               "(Q6 n'est posée qu'aux structures en difficulté). Libellés harmonisés entre les deux questions.")
    show(dumbbell(df))
    a, b = st.columns(2)
    with a:
        c, n = V.counts(df, "Q6")
        header("Q6", n, "% des structures en difficulté de recrutement")
        st.dataframe(c, hide_index=True, width="stretch")
        others(df, "Q6")
    with b:
        c, n = V.counts(df, "Q12")
        header("Q12", n)
        st.dataframe(c, hide_index=True, width="stretch")
        others(df, "Q12")

    st.divider()
    c, n = V.counts(df, "Q7")
    header("Q7", n, "posée aux structures en difficulté de recrutement")
    if n:
        fam, _ = V.family_share(df, "Q7")
        st.caption("Part des répondants citant au moins une raison de chaque famille : "
                   + " · ".join(f"{f} {p:.0f} %" for f, p in zip(fam["Famille"], fam["%"])))
        show(hbar(c, "Q7", label_limit=420))
        others(df, "Q7")

    st.divider()
    header("Q11", N)
    ch, aside = diverging(df, "Q11")
    show(ch)
    ch, aside_g = diverging(df, "Q11", by="Q1g")
    show(ch)
    st.caption("« Je ne sais pas », non représenté : " + " · ".join(
        f"{r['Groupe']} {r['Je ne sais pas']}" for _, r in pd.concat([aside, aside_g]).iterrows()))

# ---------------------------------------------------------------------------
# Compétences
# ---------------------------------------------------------------------------
with tabs[3]:
    header("Q8", N, "« Partiellement » est placé au centre")
    ch, aside = diverging(df, "Q8")
    show(ch)
    ch, aside_g = diverging(df, "Q8", by="Q1g")
    show(ch)
    st.caption("« Ne sait pas », non représenté : " + " · ".join(
        f"{r['Groupe']} {r['Ne sait pas']}" for _, r in pd.concat([aside, aside_g]).iterrows()))

    st.divider()
    c, n = V.counts(df, "Q9")
    nb = df.loc[df["Q9"] != "", "Q9"].str.split(V.MULTI_SEP, regex=True).str.len()
    header("Q9", n, f"{nb.mean():.1f} domaines cochés en moyenne")
    fam, _ = V.family_share(df, "Q9")
    st.caption("Part des répondants citant au moins un domaine de chaque famille : "
               + " · ".join(f"{f} {p:.0f} %" for f, p in zip(fam["Famille"], fam["%"])))
    weighted = st.toggle("Pondérer : chaque répondant pèse 1, quel que soit le nombre de domaines cochés",
                         help="Chaque domaine coché vaut 1 / (nombre de domaines cochés par ce répondant). "
                              "Permet de vérifier que le classement ne dépend pas des répondants qui cochent beaucoup.")
    if weighted:
        w = V.weighted_counts(df, "Q9")
        w["Famille"] = w["Modalité"].map(lambda m: V.family_of("Q9", m))
        show(hbar(w, "Q9", value="% pondéré", xtitle="% du poids total (somme = 100 %)", label_limit=380))
    else:
        show(hbar(c, "Q9", label_limit=380))
    others(df, "Q9")

    st.markdown("**Q9 selon le type de structure**")
    st.caption(f"% des répondants de chaque groupe citant le domaine. Groupes de moins de {SMALL_N} répondants : "
               "effectif / taille du groupe.")
    show(heatmap(df, "Q9"))

    st.divider()
    header("Q10", N, "question peu discriminante")
    show(stacked(df, "Q10"))

# ---------------------------------------------------------------------------
# Formation
# ---------------------------------------------------------------------------
with tabs[4]:
    c, n = V.counts(df, "Q14")
    nb = df.loc[df["Q14"] != "", "Q14"].str.split(V.MULTI_SEP, regex=True).str.len()
    header("Q14", n, f"la consigne demandait 3 éléments ; {(nb == 3).mean() * 100:.0f} % des répondants "
                     f"en ont coché exactement 3 (moyenne {nb.mean():.1f})")
    fam, _ = V.family_share(df, "Q14")
    st.caption("Part des répondants citant au moins un élément de chaque famille : "
               + " · ".join(f"{f} {p:.0f} %" for f, p in zip(fam["Famille"], fam["%"])))
    show(hbar(c, "Q14", label_limit=400))
    others(df, "Q14")

    st.divider()
    c, n = V.counts(df, "Q15")
    header("Q15", n, "les modalités relèvent de dimensions différentes, présentées séparément")
    cols = st.columns(2)
    for i, (dim, items) in enumerate(FAMILIES["Q15"].items()):
        sub = c[c["Modalité"].isin(items)].assign(Famille=dim)
        with cols[i % 2]:
            st.markdown(f"*{dim}*")
            if len(sub):
                show(hbar(sub, label_limit=260, xmax=float(c["%"].max()) * 1.3))  # même échelle partout
            else:
                st.caption("Aucune réponse.")
    others(df, "Q15")

    st.divider()
    a, b = st.columns(2)
    with a:
        header("Q13", N)
        show(stacked(df, "Q13"))
        txt = df.loc[df["Q13_autre"] != "", "Q13_autre"]
        if len(txt):
            st.markdown(f"Métiers ou compétences cités ({len(txt)})")
            st.dataframe(txt.rename("Réponse").to_frame(), hide_index=True, width="stretch", height=260)
    with b:
        header("Q16", N, "« Non » et « Non, pas particulièrement » regroupés")
        show(stacked(df, "Q16"))

# ---------------------------------------------------------------------------
# Verbatims
# ---------------------------------------------------------------------------
with tabs[5]:
    text_fields = {
        "Q17": "Q17 · Remarques libres",
        "Q13_autre": "Q13 · Nouveaux métiers ou compétences cités",
        **{f"{x}_autre": f"{x} · Précisions « Autre »" for x in QUESTIONS
           if QUESTIONS[x].get("other") and x != "Q13"},
    }
    field = st.selectbox("Champ texte", list(text_fields), format_func=text_fields.get)
    hide_empty = st.checkbox("Masquer les réponses vides (non, RAS, /…)", value=True)
    search = st.text_input("Rechercher un mot")
    v = df[[field, "Q1g", "Q2g", "Q4"]].rename(
        columns={field: "Réponse", "Q1g": "Type de structure", "Q2g": "Département", "Q4": "Fonction"})
    v = v[v["Réponse"] != ""]
    if hide_empty:
        v = v[~v["Réponse"].str.match(V.EMPTY_TEXT)]
    if search:
        v = v[v["Réponse"].str.contains(search, case=False, regex=False)]
    st.caption(f"{len(v)} réponses")
    st.dataframe(v, hide_index=True, width="stretch")

# ---------------------------------------------------------------------------
# Données
# ---------------------------------------------------------------------------
with tabs[6]:
    cols_out = ["Q1g", "Q2g"] + [c for c in df.columns if c.startswith("Q") and c not in ("Q1g", "Q2g")]
    out = df[cols_out]
    st.caption("Données nettoyées et recodées (sans détails de soumission ni nom de structure). "
               "Q1g et Q2g : type de structure et département regroupés.")
    st.dataframe(out, hide_index=True, width="stretch")
    st.download_button("Télécharger la sélection (CSV)", out.to_csv(index=False, sep=";").encode("utf-8-sig"),
                       file_name="vif_selection.csv", mime="text/csv")
    with st.expander("Libellés complets des questions"):
        st.dataframe(pd.DataFrame({"Code": list(LABEL), "Question": list(LABEL.values())}),
                     hide_index=True, width="stretch")
