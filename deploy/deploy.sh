#!/usr/bin/env bash
# Update CCSP on the server: pull, install, migrate, collect static files,
# restart, and check it answers. Run as root:  sudo bash /opt/ccsp/deploy/deploy.sh
set -euo pipefail

APP=/opt/ccsp
VENV=$APP/venv
ENV_FILE=/etc/ccsp/ccsp.env
BRANCH=${BRANCH:-main}

run_as_app() { sudo -u ccsp -H bash -c "set -a; source $ENV_FILE; set +a; cd $APP; $*"; }

echo "==> Backing up the database"
bash $APP/deploy/backup.sh

echo "==> Fetching $BRANCH"
PREV=$(sudo -u ccsp -H git -C $APP rev-parse HEAD)
sudo -u ccsp -H git -C $APP fetch --quiet origin "$BRANCH"
sudo -u ccsp -H git -C $APP merge --ff-only --quiet "origin/$BRANCH"
NEW=$(sudo -u ccsp -H git -C $APP rev-parse HEAD)
echo "    $PREV -> $NEW"

rollback() {
  echo "!!  Step failed. Returning the code to $PREV and restarting." >&2
  sudo -u ccsp -H git -C $APP reset --hard --quiet "$PREV"
  systemctl restart ccsp || true
  echo "!!  If a migration had already run, restore the backup listed above." >&2
  exit 1
}
trap rollback ERR

echo "==> Installing Python packages"
run_as_app "$VENV/bin/pip install --quiet -r requirements.txt"

echo "==> Checking settings"
run_as_app "$VENV/bin/python manage.py check --deploy --fail-level ERROR"

echo "==> Migrating the database"
run_as_app "$VENV/bin/python manage.py migrate --noinput"

echo "==> Collecting static files"
run_as_app "$VENV/bin/python manage.py collectstatic --noinput --verbosity 0"

echo "==> Restarting"
systemctl restart ccsp
sleep 2
HOST=$(grep -E '^CCSP_ALLOWED_HOSTS=' $ENV_FILE | cut -d= -f2 | cut -d, -f1)
CODE=$(curl -s -o /dev/null -w '%{http_code}' --unix-socket /run/ccsp/gunicorn.sock -H "Host: $HOST" -H "X-Forwarded-Proto: https" http://localhost/)
trap - ERR
if [ "$CODE" != "200" ]; then
  echo "!!  The site answered HTTP $CODE. Check: journalctl -u ccsp -n 50" >&2
  exit 1
fi
echo "==> Done. $NEW is live."
