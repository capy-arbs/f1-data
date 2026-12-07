"""Season Tracker — standings and progression charts."""

import streamlit as st

from charts.season_charts import points_accumulation_chart, position_progression_chart
from db.schema import init_db
from labels import driver_codes
from queries.standings import (
    get_available_seasons,
    get_constructor_standings,
    get_driver_standings,
    get_missing_completed_races,
    get_position_progression,
    get_rounds_for_season,
)

init_db()

st.title("Standings")

# Fires when the DB is missing a race whose date has passed, not on a long
# calendar gap. Auto-refresh runs Mon/Wed (.github/workflows/refresh-data.yml).
missing = get_missing_completed_races()
if missing:
    names = ", ".join(m["race_name"] for m in missing[:3])
    extra = f" + {len(missing) - 3} more" if len(missing) > 3 else ""
    st.warning(
        f"Results are missing for recent race(s): **{names}**{extra}. "
        "They refresh automatically on Mondays and Wednesdays."
    )

seasons = get_available_seasons()
if not seasons:
    st.warning("No data in the database.")
    st.stop()

season = st.selectbox("Season", seasons)
rounds = get_rounds_for_season(season)

if not rounds:
    st.warning(f"No race data for {season}.")
    st.stop()

# Standings tables
st.subheader(f"{season} Championship Standings")
col1, col2 = st.columns(2)

with col1:
    st.markdown("**Drivers**")
    driver_df = get_driver_standings(season)
    if not driver_df.empty:
        driver_df["code"] = driver_codes(driver_df)
        st.dataframe(
            driver_df.rename(columns={
                "position": "Pos", "code": "Driver", "constructor": "Team",
                "points": "Points", "wins": "Wins",
            })[["Pos", "Driver", "Team", "Points", "Wins"]],
            hide_index=True,
            use_container_width=True,
        )

with col2:
    st.markdown("**Constructors**")
    constructor_df = get_constructor_standings(season)
    if constructor_df.empty and season < 1958:
        st.info("The constructors' championship began in 1958.")
    elif not constructor_df.empty:
        st.dataframe(
            constructor_df.rename(columns={
                "position": "Pos", "constructor": "Team",
                "points": "Points", "wins": "Wins",
            })[["Pos", "Team", "Points", "Wins"]],
            hide_index=True,
            use_container_width=True,
        )

# Position progression
st.subheader("Championship Position Progression")
progression_df = get_position_progression(season)
if not progression_df.empty:
    fig = position_progression_chart(progression_df)
    st.plotly_chart(fig, use_container_width=True)
else:
    st.info("No standings progression data available for this season.")

# Points accumulation
st.subheader("Points Accumulation")
if not progression_df.empty:
    fig = points_accumulation_chart(progression_df)
    st.plotly_chart(fig, use_container_width=True)
