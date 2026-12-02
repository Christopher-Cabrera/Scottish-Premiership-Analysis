import sqlite3
import os
import requests 
import json
from bs4 import BeautifulSoup
import http.client
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
db_path = os.path.join(BASE_DIR, "db", "prem.db")
connection = sqlite3.connect(db_path)
cursor = connection.cursor()

cursor.execute('''DROP TABLE IF EXISTS statistics''')
cursor.execute('''CREATE TABLE IF NOT EXISTS statistics(
stat_id INT UNIQUE,
fixture_id INT,
fixture_name TEXT,
fixture_date DATETIME,
name TEXT,
value INT,
participant_id INT);''')
cursor.execute('''DROP TABLE IF EXISTS fixtures''')
cursor.execute('''CREATE TABLE IF NOT EXISTS fixtures(
fix_id INTEGER PRIMARY KEY,
date DATETIME,
name TEXT,
result TEXT);''')

cursor.execute(''' DROP TABLE IF EXISTS teams''')
cursor.execute('''CREATE TABLE IF NOT EXISTS teams(
id INTEGER PRIMARY KEY AUTOINCREMENT,
team_id INT,
name TEXT NOT NULL,
gf INT,
ga INT,
shots INT,
sog INT
);''')


#authentication
token = os.getenv("TOKEN")
headers = {
    "Authorization": f"Bearer {token}"
    }

conn = http.client.HTTPSConnection("api.sportmonks.com/v3/football")
url = "https://api.sportmonks.com/v3/football/teams/seasons/28275?"
response = requests.request("GET", url, params={"api_token":token})
data = response.json()
teams = data["data"]
for team_data in teams:
    team_id = team_data ["id"]
    name = team_data["name"]
        #print(fix_id)
    cursor.execute("""INSERT INTO teams(team_id,name)
    VALUES(?,?)""",(team_id, name))

page = 1
while True:
    url = f"https://api.sportmonks.com/v3/football/fixtures?order=desc&filters=fixtureSeasons:28275&page={page}"
    response = requests.request("GET", url, params={"api_token":token})
    data = response.json()
    fixtures = data["data"]
    for fix_data in fixtures:
        fix_id = fix_data ["id"]
        date = fix_data["starting_at"]
        name = fix_data["name"]
        result = fix_data["result_info"]
        print(fixtures)
        cursor.execute("""INSERT OR IGNORE INTO fixtures(fix_id, date, name, result)
        VALUES(?,?,?,?)""",(fix_id, date, name, result))
    if not data["pagination"]["has_more"]:
            break
    page += 1
team_ids = [team["id"] for team in teams]
for team_id in team_ids:
    url = f"https://api.sportmonks.com/v3/football/fixtures/between/2026-07-31/2026-12-06/{team_id}?include=statistics.type"
    response = requests.request("GET", url, params={"api_token":token})
    data = response.json()
    fixtures = data["data"]
    for fixture in fixtures:
        fixture_id = fixture["id"]
        fixture_name = fixture["name"]
        fixture_date = fixture["starting_at"]
        statistics = fixture["statistics"]
        for stats in statistics:
            stat_id = stats["id"]
            name = stats ["type"]["name"]
            value = stats["data"]["value"]
            participant_id = stats["participant_id"]
            #print(fixture_id,fixture_name,name,value,participant_id)
            cursor.execute("""INSERT OR IGNORE INTO statistics(stat_id,fixture_id,fixture_name,fixture_date,name,value,participant_id)
            VALUES(?,?,?,?,?,?,?)""",(stat_id,fixture_id,fixture_name,fixture_date,name,value,participant_id))

#Use Copilot to replicate my data loading process for the three previous seasons of the Premier League. 
## allowing for significantly more training data.
url = "https://api.sportmonks.com/v3/football/seasons/28275?include=league"
response = requests.request("GET", url, params={"api_token":token})
data = response.json()["data"]
league_id = data.get("league_id")
if league_id is None:
    league_id = data["league"]["id"]

url = f"https://api.sportmonks.com/v3/football/leagues/{league_id}?include=seasons"
response = requests.request("GET", url, params={"api_token":token})
league_seasons = response.json()["data"]["seasons"]
league_seasons.sort(
    key=lambda season: season.get("starting_at") or season.get("name", ""),
    reverse=True
)
season_ids = [int(season["id"]) for season in league_seasons]
current_season_index = season_ids.index(28275)
historical_season_ids = season_ids[current_season_index + 1:current_season_index + 4]
if len(historical_season_ids) != 3:
    raise ValueError("The API did not return three previous seasons")

for season_id in historical_season_ids:
    #get all teams in the season
    url = f"https://api.sportmonks.com/v3/football/teams/seasons/{season_id}?"
    response = requests.request("GET", url, params={"api_token":token})
    historical_teams = response.json()["data"]
    historical_team_ids = [team["id"] for team in historical_teams]

    for team_data in historical_teams:
        team_id = team_data["id"]
        name = team_data["name"]
        existing_team = cursor.execute(
            "SELECT team_id FROM teams WHERE team_id = ?",
            (team_id,)
        ).fetchone()
        if existing_team is None:
            cursor.execute("""INSERT INTO teams(team_id,name)
            VALUES(?,?)""",(team_id, name))

    #get all fixtures in the season
    season_fixtures = []
    page = 1
    while True:
        url = f"https://api.sportmonks.com/v3/football/fixtures?order=desc&filters=fixtureSeasons:{season_id}&page={page}"
        response = requests.request("GET", url, params={"api_token":token})
        data = response.json()
        fixtures = data["data"]
        season_fixtures.extend(fixtures)
        for fix_data in fixtures:
            fix_id = fix_data["id"]
            date = fix_data["starting_at"]
            name = fix_data["name"]
            result = fix_data["result_info"]
            cursor.execute("""INSERT OR IGNORE INTO fixtures(fix_id, date, name, result)
            VALUES(?,?,?,?)""",(fix_id, date, name, result))
        if not data["pagination"]["has_more"]:
            break
        page += 1

    season_fixture_ids = [fixture["id"] for fixture in season_fixtures]
    fixture_dates = [
        fixture["starting_at"][:10]
        for fixture in season_fixtures
        if fixture.get("starting_at")
    ]
    start_date = min(fixture_dates)
    end_date = max(fixture_dates)

    #get the same statistics for the season
    for team_id in historical_team_ids:
        page = 1
        while True:
            url = f"https://api.sportmonks.com/v3/football/fixtures/between/{start_date}/{end_date}/{team_id}?include=statistics.type&page={page}"
            response = requests.request("GET", url, params={"api_token":token})
            data = response.json()
            fixtures = data["data"]
            for fixture in fixtures:
                if fixture["id"] not in season_fixture_ids:
                    continue
                fixture_id = fixture["id"]
                fixture_name = fixture["name"]
                fixture_date = fixture["starting_at"]
                statistics = fixture["statistics"]
                for stats in statistics:
                    stat_id = stats["id"]
                    name = stats["type"]["name"]
                    value = stats["data"]["value"]
                    participant_id = stats["participant_id"]
                    cursor.execute("""INSERT OR IGNORE INTO statistics(stat_id,fixture_id,fixture_name,fixture_date,name,value,participant_id)
                    VALUES(?,?,?,?,?,?,?)""",(stat_id,fixture_id,fixture_name,fixture_date,name,value,participant_id))
            if not data["pagination"]["has_more"]:
                break
            page += 1

#def get_stats():
connection.commit()
