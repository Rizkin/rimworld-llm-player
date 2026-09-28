"""Read-only: list reflex food / all set_work_priority rows with timing. Usage: food_rows.py DB"""

import json
import sqlite3
import sys

con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
first = con.execute("select min(created_at), min(game_tick) from actions").fetchone()
print("first action", first)
for r in con.execute(
    "select created_at, game_tick, source, args_json, result, outcome_class, category from actions "
    "where semantic='set_work_priority' and not (args_json like '%Firefighter%') order by created_at"
):
    print(r)
fire = con.execute(
    "select count(*), min(created_at), max(created_at) from actions where args_json like '%Firefighter%'"
).fetchone()
print("firefighter rows", fire)
for r in con.execute("select created_at, label, active, cleared_tick, first_seen_tick from alerts where lower(label) like '%food%' or lower(label) like '%fire%'"):
    print("alert", r)
print(json.dumps([r for r in con.execute("select created_at, game_tick, food_days from dashboard_metric_samples order by id limit 6")]))
