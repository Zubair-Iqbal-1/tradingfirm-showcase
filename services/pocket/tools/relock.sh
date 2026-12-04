#!/bin/sh
# PocketTrading — make the two lock files again (S34), inside a throwaway container with the network (the owner's click):
#   docker run --rm --network bridge --memory 1g --memory-swap 1g -v <repo>/services/pocket:/src:ro \
#     -v <repo>/data/pocket-locks:/out python:3.12-slim@sha256:<the Dockerfile's digest> sh /src/tools/relock.sh
# It starts from the locks as they are, so only what requirements*.txt changed moves; every hash is checked by an install.
# The result is in /out (git-ignored data/pocket-locks): compared, then copied into services/pocket by hand.
set -eu
pip install -q --root-user-action=ignore pip-tools==7.7.0
cp /src/requirements.lock /src/requirements-dev.lock /out/
cd /out
for name in requirements requirements-dev; do
  pip-compile -q --generate-hashes --allow-unsafe --strip-extras --output-file "$name.lock" "/src/$name.txt"
done
pip install -q --root-user-action=ignore --require-hashes -r requirements-dev.lock
python -c "import exchange_calendars, numpy, pandas; print(pandas.__version__, numpy.__version__, exchange_calendars.__version__); c = exchange_calendars.get_calendar('XNYS'); print(c.session_close('2026-11-27'))"
grep -c -- '--hash=' requirements.lock requirements-dev.lock
