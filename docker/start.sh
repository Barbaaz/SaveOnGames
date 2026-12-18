#!/bin/sh
# Container start: create / update the database (waiting for PostgreSQL to be up), load the
# demo data the first time if the file is there, else, on a test copy (SAMPLE_DATA=1, set in
# docker-compose.yml and never on the real site), the invented sample data (database/sample.py);
# then serve the site on port 5000.
# DEMO_MODE=1 (the teste/ launchers): also the made-up marketplace users the first time, with
# demo_eva as a moderator so testers can see the moderators' page, on either kind of data.
set -e

DEMO=${DEMO_FILE:-/app/database/demo/demo.json.gz}
# Safari unpacks .gz files on download
[ -f "$DEMO" ] || [ ! -f "${DEMO%.gz}" ] || DEMO=${DEMO%.gz}
if [ -f "$DEMO" ]; then
    python -m database.setup --wait 120 --demo "$DEMO"
else
    python -m database.setup --wait 120
    if [ "${SAMPLE_DATA:-0}" = "1" ]; then
        # an empty database gets the sample, a sample one is moved to today, any other is left alone
        python -m database.sample --if-empty
    fi
fi
if [ "$DEMO_MODE" = "1" ]; then
    python -m database.demo_market --if-missing
    python -m database.users role demo_eva moderator
fi

exec waitress-serve --host=0.0.0.0 --port=5000 app.web:app
