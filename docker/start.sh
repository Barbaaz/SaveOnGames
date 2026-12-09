#!/bin/sh
# Container start: create / update the database (waiting for PostgreSQL to be up), load the
# demo data the first time if the file is there, else the invented sample data (database/sample.py),
# then serve the site on port 5000.
set -e

DEMO=/app/database/demo/demo.json.gz
if [ -f "$DEMO" ]; then
    python -m database.setup --wait 120 --demo "$DEMO"
else
    python -m database.setup --wait 120
    # an empty database gets the invented sample; one with games is left as it is
    python -m database.sample --if-empty
fi

exec waitress-serve --host=0.0.0.0 --port=5000 app.web:app
