#!/bin/sh
# Container start: create / update the database (waiting for PostgreSQL to be up), load the
# demo data the first time if the file is there, else, on a test copy (SAMPLE_DATA=1, set in
# docker-compose.yml and never on the real site), the invented sample data (database/sample.py);
# then serve the site on port 5000.
set -e

DEMO=${DEMO_FILE:-/app/database/demo/demo.json.gz}
if [ -f "$DEMO" ]; then
    python -m database.setup --wait 120 --demo "$DEMO"
else
    python -m database.setup --wait 120
    if [ "${SAMPLE_DATA:-0}" = "1" ]; then
        # an empty database gets the sample, a sample one is moved to today, any other is left alone
        python -m database.sample --if-empty
    fi
fi

exec waitress-serve --host=0.0.0.0 --port=5000 app.web:app
