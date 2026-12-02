from re import S
import sqlite3
import os
import pandas as pd

#Establish connection to Database for SQL querying
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
db_path = os.path.join(BASE_DIR, "db", "prem.db")

#Specify team ids, allowing teams to be referenced by name
##Will be necessary for front end use without access to api info
teams = {
    "Motherwell": 309,
    "Kilmarnock": 180,
    "Aberdeen": 273,
    "Falkirk": 770,
    "Hibernian": 66,
    "Celtic": 53,
    "Hearts": 314,
    "Dundee": 284,
    "Rangers": 62,
    "Dundee United": 282,
    "St. Mirren": 496,
    "St. Johnstone": 734
}
connection = sqlite3.connect(db_path)
def get_ids():
    query = """ 
    SELECT team_id, name
    FROM teams;
    """
    with sqlite3.Connection(db_path) as conn:
        df = pd.read_sql_query(query, conn)
    return df
ids = get_ids()
#print(ids)

#query call retrieves that 10 most recent matches played by any team, 
#can be chosen from team in internal code, or from a user response eventually.
#should use these fixtures to extract statistics for building a 
#recent team profile
def get_recent_fixtures(name):
    query = """
    SELECT *
    FROM fixtures
    WHERE name LIKE ?
        AND result IS NOT NULL
    ORDER by date DESC
    LIMIT 10;
    """
    with sqlite3.connect(db_path) as conn:
        df = pd.read_sql_query(query,conn,params=(f"%{name}%",))
    #return df
#TEST ANY TEAM HERE
name = "Motherwell"
fixtures = get_recent_fixtures(name)
fixture_df = fixtures
#print(fixtures)

#Query for retrieving all statistics from the last 10 matches of any team
## Left Join and Subquery needed to Specify ALL stats from 10 unique fixtures rather than 10 most recent stats
def get_recent_stats(participant_id):
    query = """
    SELECT stat_id, fixture_id, fixture_date, statistics.name, value, participant_id, result
    FROM statistics
        LEFT JOIN fixtures
        ON statistics.fixture_id = fixtures.fix_id
    WHERE participant_id = ?
        AND statistics.fixture_id IN (
            SELECT DISTINCT statistics.fixture_id
            FROM statistics
            LEFT JOIN fixtures
                ON statistics.fixture_id = fixtures.fix_id
            WHERE statistics.participant_id = ?
                AND fixtures.result IS NOT NULL
            ORDER BY statistics.fixture_date DESC
            LIMIT 10)
    ORDER BY statistics.fixture_date DESC
"""
    with sqlite3.connect(db_path) as conn:
        df = pd.read_sql_query(query, conn, params=(participant_id,participant_id,))
       ##Convert dataframe with recent statistics in Wide format table
        wide_fmt_prf = df.pivot_table(
            index =["fixture_id", "fixture_date"],
            columns = "name",
            values = "value",
            aggfunc="first"
        ).reset_index()
        wide_fmt_prf.columns.name = None
        results = df.drop_duplicates("fixture_id").set_index("fixture_id")["result"]
        wide_fmt_prf["result"] = wide_fmt_prf["fixture_id"].map(results)
        #convert stats into all numeric values
        stat_columns = [
    col for col in wide_fmt_prf.columns
    if col not in ["fixture_id", "fixture_date", "result"]
]
        wide_fmt_prf[stat_columns] = wide_fmt_prf[stat_columns].apply(
            pd.to_numeric, errors="coerce")
        return(wide_fmt_prf)
#table with all stats from last 10 matches of all 12 teams
all_team_stats = []
for team_name, participant_id in teams.items():
    recent_stats = get_recent_stats(participant_id)
    recent_stats["participant_id"] = participant_id
    recent_stats["team_name"] = team_name

    all_team_stats.append(recent_stats)

all_team_stats = pd.concat(all_team_stats, ignore_index=True)
print(all_team_stats)

with sqlite3.connect(db_path) as conn:
    all_team_stats.to_sql(
        "team_match_stats",
        conn,
        if_exists="replace",
        index=False
    )

#print(recent_stats)

#table with average stats for all 12 teams from last 10 matches
stat_columns = [
    column
    for column in all_team_stats.columns
    if column not in [
        "fixture_id",
        "fixture_date",
        "result",
        "participant_id",
        "team_name",
    ]
]
team_columns = ["participant_id", "team_name"]

avg_profile = (
    all_team_stats.groupby(team_columns)[stat_columns]
    .mean()
    .reset_index()
)

print(avg_profile)
with sqlite3.connect(db_path) as conn:
    avg_profile.to_sql(
        "team_profiles",
        conn,
        if_exists="replace",
        index=False
    )

alpha = 0.3
weighted_profiles = []
for (participant_id, team_name), team_stats in all_team_stats.groupby(team_columns):
    weighted_averages = (
        team_stats.sort_values("fixture_date")[stat_columns]
        .ewm(alpha=alpha, adjust=True, ignore_na=True)
        .mean()
        .iloc[-1]
    )
    weighted_profiles.append(
        {
            "participant_id": participant_id,
            "team_name": team_name,
            **weighted_averages.dropna().to_dict(),
        }
    )

weighted_profile = pd.DataFrame(weighted_profiles)
with sqlite3.connect(db_path) as conn:
    weighted_profile.to_sql(
        "team_weighted_profiles",
        conn,
        if_exists="replace",
        index=False
    )












# fix_ids = fixture_df["fix_id"].iloc[:10].tolist()
# print(fix_ids)
# def rec_fix_stats(fix_ids):
#     query = """
#     SELECT *
#     FROM statistics
#     WHERE fixture_id in ({})
#     ORDER by fixture_date DESC;
#     """ .format(",".join("?" for _ in fix_ids))
#     with sqlite3.connect(db_path) as conn:
#         df_2 = pd.read_sql_query(query, conn, params=(fix_ids))
#     return df_2

# recent_stats = rec_fix_stats(fix_ids)
# print(recent_stats)