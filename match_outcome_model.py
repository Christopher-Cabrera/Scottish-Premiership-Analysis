import os
import sqlite3

import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, balanced_accuracy_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
db_path = os.path.join(BASE_DIR, "db", "prem.db")
recent_matches = 10
alpha = 0.3


def get_match_stats():
    query = """
    SELECT fixtures.fix_id AS fixture_id, fixtures.date AS fixture_date,
           fixtures.name AS fixture_name, fixtures.result,
           statistics.participant_id, teams.name AS team_name,
           statistics.name AS stat_name, statistics.value
    FROM fixtures
    JOIN statistics ON fixtures.fix_id = statistics.fixture_id
    JOIN teams ON statistics.participant_id = teams.team_id
    WHERE fixtures.result IS NOT NULL
    ORDER BY fixtures.date, fixtures.fix_id;
    """
    with sqlite3.connect(db_path) as conn:
        df = pd.read_sql_query(query, conn)
        teams = pd.read_sql_query(
            "SELECT team_id, name FROM teams;",
            conn,
        )

    if df.empty:
        raise ValueError("No completed match statistics found")

    match_stats = df.pivot_table(
        index=[
            "fixture_id",
            "fixture_date",
            "fixture_name",
            "result",
            "participant_id",
            "team_name",
        ],
        columns="stat_name",
        values="value",
        aggfunc="first",
    ).reset_index()
    match_stats.columns.name = None

    stat_columns = [
        column
        for column in match_stats.columns
        if column not in [
            "fixture_id",
            "fixture_date",
            "fixture_name",
            "result",
            "participant_id",
            "team_name",
        ]
        and column.strip().casefold() not in {
            "assists"
        }
    ]
    match_stats[stat_columns] = match_stats[stat_columns].apply(
        pd.to_numeric,
        errors="coerce",
    )
    match_stats = match_stats.sort_values(
        ["fixture_date", "fixture_id"]
    ).reset_index(drop=True)
    return match_stats, stat_columns, teams


def get_outcome(result, home_team, away_team):
    result = str(result).casefold()
    if "draw" in result:
        return "draw"
    if result.startswith(f"{home_team} won".casefold()):
        return "home_win"
    if result.startswith(f"{away_team} won".casefold()):
        return "away_win"
    raise ValueError(f"Unknown result for {home_team} vs {away_team}: {result}")


def get_team_form(history, stat_columns):
    recent = pd.DataFrame(history[-recent_matches:])
    metrics = stat_columns + ["points"]
    average = recent[metrics].mean()
    weighted_average = (
        recent[metrics]
        .ewm(alpha=alpha, adjust=True, ignore_na=True)
        .mean()
        .iloc[-1]
    )
    
    return average, weighted_average




def get_match_features(home_history, away_history, stat_columns):
    home_average, home_weighted = get_team_form(home_history, stat_columns)
    away_average, away_weighted = get_team_form(away_history, stat_columns)

    features = {}
    for stat in stat_columns + ["points"]:
        features[f"average_{stat}"] = home_average[stat] - away_average[stat]
        features[f"weighted_{stat}"] = (
            home_weighted[stat] - away_weighted[stat]
        )
    return features


def update_history(histories, fixture_rows, home_id, away_id, outcome, stat_columns):
    points = {
        "home_win": (3, 0),
        "draw": (1, 1),
        "away_win": (0, 3),
    }[outcome]
    match_teams = {
        int(row["participant_id"]): row
        for _, row in fixture_rows.iterrows()
    }

    for team_id, team_points in ((home_id, points[0]), (away_id, points[1])):
        row = match_teams.get(team_id)
        if row is None:
            raise ValueError(f"Missing statistics for team id {team_id}")
        match = {stat: row[stat] for stat in stat_columns}
        match["points"] = team_points
        histories[team_id].append(match)


def get_training_data():
    match_stats, stat_columns, teams = get_match_stats()
    team_ids = dict(zip(teams["name"], teams["team_id"].astype(int)))
    histories = {team_id: [] for team_id in team_ids.values()}
    features = []
    outcomes = []

    for fixture_id, fixture_rows in match_stats.groupby("fixture_id", sort=False):
        fixture = fixture_rows.iloc[0]
        match_teams = fixture["fixture_name"].split(" vs ", maxsplit=1)
        if len(match_teams) != 2:
            raise ValueError(f"Could not read teams for fixture {fixture_id}")
        home_team, away_team = [team.strip() for team in match_teams]
        if home_team not in team_ids or away_team not in team_ids:
            raise ValueError(f"Team missing from teams table in fixture {fixture_id}")

        outcome = get_outcome(fixture["result"], home_team, away_team)
        home_id = team_ids[home_team]
        away_id = team_ids[away_team]

        if histories[home_id] and histories[away_id]:
            features.append(
                get_match_features(
                    histories[home_id],
                    histories[away_id],
                    stat_columns,
                )
            )
            outcomes.append(outcome)

        update_history(
            histories,
            fixture_rows,
            home_id,
            away_id,
            outcome,
            stat_columns,
        )

    return pd.DataFrame(features), pd.Series(outcomes, name="result")


def make_model():
    return make_pipeline(
        SimpleImputer(strategy="median"),
        StandardScaler(),
        LogisticRegression(max_iter=1000, class_weight="balanced"),
    )


def train_model():
    features, outcomes = get_training_data()
    if outcomes.nunique() < 2:
        raise ValueError("Training data needs at least two different outcomes")
    model = make_model()
    model.fit(features, outcomes)
    return model


def evaluate_model(test_fraction=0.1):
    if not 0 < test_fraction < 1:
        raise ValueError("test_fraction must be between 0 and 1")

    features, outcomes = get_training_data()
    split = int(len(features) * (1 - test_fraction))
    if split < 2 or split >= len(features):
        raise ValueError("Not enough matches for a chronological train/test split")
    if outcomes.iloc[:split].nunique() < 2:
        raise ValueError("Training data needs at least two different outcomes")

    model = make_model()
    model.fit(features.iloc[:split], outcomes.iloc[:split])
    predictions = model.predict(features.iloc[split:])
    actual = outcomes.iloc[split:]
    return {
        "accuracy": accuracy_score(actual, predictions),
        "balanced_accuracy": balanced_accuracy_score(actual, predictions),
        "training_matches": split,
        "test_matches": len(actual),
        "actual": actual.reset_index(drop=True).tolist(),
        "predictions": predictions.tolist()
    }

def predict_match(model, home_team, away_team):
    match_stats, stat_columns, teams = get_match_stats()
    team_ids = dict(zip(teams["name"], teams["team_id"].astype(int)))
    if home_team not in team_ids or away_team not in team_ids:
        raise ValueError("Both teams must exist in the teams table")
    if home_team == away_team:
        raise ValueError("Choose two different teams")

    histories = {team_id: [] for team_id in team_ids.values()}
    for fixture_id, fixture_rows in match_stats.groupby("fixture_id", sort=False):
        fixture = fixture_rows.iloc[0]
        match_teams = fixture["fixture_name"].split(" vs ", maxsplit=1)
        if len(match_teams) != 2:
            raise ValueError(f"Could not read teams for fixture {fixture_id}")
        old_home, old_away = [team.strip() for team in match_teams]
        outcome = get_outcome(fixture["result"], old_home, old_away)
        update_history(
            histories,
            fixture_rows,
            team_ids[old_home],
            team_ids[old_away],
            outcome,
            stat_columns,
        )

    home_history = histories[team_ids[home_team]]
    away_history = histories[team_ids[away_team]]
    if not home_history or not away_history:
        raise ValueError("Both teams need completed match history to make a prediction")

    features = pd.DataFrame(
        [
            get_match_features(
                home_history,
                away_history,
                stat_columns,
            )
        ]
    )
    probabilities = model.predict_proba(features)[0]
    return {
        "home_team": home_team,
        "away_team": away_team,
        "probabilities": dict(
            (str(outcome), float(probability))
            for outcome, probability in zip(model.classes_, probabilities)
        ),
        "predicted_outcome": model.predict(features)[0],
    }


if __name__ == "__main__":
    print(evaluate_model())


#preparation for CSV data loading
results = evaluate_model()
metric_df = pd.DataFrame([{
    "accuracy": results["accuracy"],
    "balanced_accuracy": results["balanced_accuracy"],
    "training_matches": results["training_matches"],
    "test_matches": results["test_matches"]
}])
print(metric_df)

outcomes_df = pd.DataFrame({
    "actual_outcome": results["actual"],
    "predicted_outcome": results["predictions"]
})

print(outcomes_df)

metric_df.to_csv("model_metrics.csv", index=False)
outcomes_df.to_csv("model_outcomes.csv", index=False)