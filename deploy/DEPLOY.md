# Deploying CCSP (Scam Check) on Debian 12

This guide puts the platform online: the public website, the USSD and SMS
gateway callbacks, and the staff console, on one Debian 12 server.

```
Public (phones, browsers) ──HTTPS──▶ Nginx ──▶ gunicorn (ccsp service) ──▶ PostgreSQL
USSD/SMS provider ─────────HTTPS──▶   │
Staff on LAN/VPN only ─────HTTPS──▶   └─ /console/, admin and /simulator/ refuse all other addresses
```

## Which server?

**Use a separate VM if you can.** CCSP must be reachable from the internet: the
public uses the website, and your USSD/SMS provider calls the server for every
dial-in and text. A small Debian 12 VM (2 vCPU, 2 GB RAM, 20 GB disk) is enough.
Put it on its own VLAN or DMZ so that, if it were ever compromised, it can't reach
the office LAN, the PBX or other servers.

### Why not the DIDOps server

The DIDOps server is designed to be **internal only**: its firewall accepts
connections from the LAN only, and it can reach the PBX's database. Putting CCSP
on it means opening that machine to the internet, which weakens the protection
DIDOps was built around.

It would work technically. There are no clashes: DIDOps uses port 3000 and the
`didops` user and database, while CCSP uses a socket, the `ccsp` user and its own
database. But the security trade-off isn't worth it for a public service. If you
still choose it, see [Sharing a server with DIDOps](#sharing-a-server-with-didops)
at the end.

## What you need first

- A Debian 12 server with a fixed IP and `sudo` access.
- A public DNS record, for example `scamcheck.skywavetech.co.zm`, pointing to the
  server's public IP. On the MikroTik, forward TCP 80 and 443 to the server.
- Outbound internet from the server to Debian mirrors, PyPI (`pypi.org`,
  `files.pythonhosted.org`), GitHub and Let's Encrypt.
- A GitHub deploy key on the CCSP repo, if the repo is private.

The examples use `scamcheck.skywavetech.co.zm`. Replace it everywhere it appears.

## 1. System packages

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y git curl python3-venv python3-dev build-essential \
    postgresql nginx certbot python3-certbot-nginx ufw
```

Debian 12 ships Python 3.11 and PostgreSQL 15. Both are fine.

## 2. App user, folders and code

```bash
sudo adduser --system --group --home /var/lib/ccsp --shell /usr/sbin/nologin ccsp
sudo install -d -o ccsp -g ccsp -m 750 /var/lib/ccsp/cache
sudo install -d -o ccsp -g www-data -m 750 /opt/ccsp
```

The repo is public, so it can be cloned directly. If you make it private again,
add a deploy key first and use the `git@github.com:` address instead.

```bash
sudo -u ccsp -H git clone https://github.com/mubanga1319-max/CCSP.git /opt/ccsp
sudo -u ccsp -H python3 -m venv /opt/ccsp/venv
sudo -u ccsp -H /opt/ccsp/venv/bin/pip install -r /opt/ccsp/requirements.txt
```

## 3. Database

```bash
DB_PASS=$(python3 -c "import secrets; print(secrets.token_urlsafe(24))"); echo "$DB_PASS"
sudo -u postgres psql -c "CREATE ROLE ccsp LOGIN PASSWORD '$DB_PASS';"
sudo -u postgres createdb -O ccsp ccsp
```

Keep the printed password for the next step. PostgreSQL listens on localhost
only by default: leave it that way.

## 4. Settings

```bash
sudo install -d -m 750 -o root -g ccsp /etc/ccsp
sudo install -m 640 -o root -g ccsp /opt/ccsp/deploy/env.production.example /etc/ccsp/ccsp.env
sudo nano /etc/ccsp/ccsp.env
```

Fill in:

| Setting | What to put |
| --- | --- |
| `CCSP_SECRET_KEY`, `CCSP_HASH_SALT`, `CCSP_GATEWAY_TOKEN` | Three different values from `python3 -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `CCSP_DB_PASSWORD` | The password from step 3 |
| `CCSP_ADMIN_PATH` | An unguessable path ending in `/`, for example `staff-k3v9q2/` |
| `CCSP_ALLOWED_HOSTS`, `CCSP_CSRF_TRUSTED_ORIGINS` | Your address |

Never share or commit this file.

## 5. Prepare the database and create your login

```bash
cd /opt/ccsp
sudo -u ccsp -H bash -c 'set -a; source /etc/ccsp/ccsp.env; set +a; \
  venv/bin/python manage.py migrate && \
  venv/bin/python manage.py collectstatic --noinput && \
  venv/bin/python manage.py createsuperuser'
```

Create a separate login for each team member later, from the console (**Users**).
Give triage staff only the permissions they need, not superuser.

## 6. Start the app

```bash
sudo cp /opt/ccsp/deploy/ccsp.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ccsp
sudo systemctl status ccsp --no-pager
```

## 7. Nginx

Edit the site file first: your address, your `CCSP_ADMIN_PATH` (without the
trailing `/`) in place of `staff-REPLACE-ME`, and your LAN/VPN ranges in the
`allow` lines.

```bash
sudo cp /opt/ccsp/deploy/nginx-ccsp-proxy.conf /etc/nginx/snippets/ccsp-proxy.conf
sudo cp /opt/ccsp/deploy/nginx-ccsp.conf /etc/nginx/sites-available/ccsp
sudo nano /etc/nginx/sites-available/ccsp
sudo ln -s /etc/nginx/sites-available/ccsp /etc/nginx/sites-enabled/ccsp
```

The HTTPS block points at a certificate that doesn't exist yet, so get the
certificate before reloading (next step).

## 8. HTTPS certificate

Comment out the whole `listen 443` server block for a moment, then:

```bash
sudo nginx -t && sudo systemctl reload nginx
sudo certbot certonly --webroot -w /var/www/html -d scamcheck.skywavetech.co.zm
```

Uncomment the 443 block again, then:

```bash
sudo nginx -t && sudo systemctl reload nginx
```

Certbot renews the certificate automatically. Check with
`sudo certbot renew --dry-run`.

## 9. Firewall

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from 10.0.0.0/8 to any port 22 proto tcp     # SSH from the LAN only
sudo ufw allow 80,443/tcp                                     # public website and gateway
sudo ufw enable
```

Replace `10.0.0.0/8` with your LAN/VPN range.

## 10. Backups

```bash
echo '15 2 * * * root bash /opt/ccsp/deploy/backup.sh >/dev/null' | sudo tee /etc/cron.d/ccsp-backup
sudo bash /opt/ccsp/deploy/backup.sh
```

Backups go to `/var/backups/ccsp` and are kept for 14 days. Copy that folder to
the Synology NAS as well, so a backup survives the server.

## 11. Check it works

- `https://scamcheck.skywavetech.co.zm/`: the public website.
- From the LAN: `https://scamcheck.skywavetech.co.zm/console/` and the admin path.
- From outside the LAN (for example on mobile data), `/console/` must show **403 Forbidden**.
- From the LAN, `/simulator/` lets you test the USSD menus. It uses the real
  database, so test with made-up numbers and reject the test cases afterwards.

## Updating

Push changes to `main` on GitHub, then on the server:

```bash
sudo bash /opt/ccsp/deploy/deploy.sh
```

It backs up the database, pulls the code, installs packages, checks the settings,
migrates, collects static files, restarts and checks the site answers. If a step
fails, it puts the previous code back.

## Connecting the USSD/SMS provider

When you have a provider account and a short code:

1. In the provider's dashboard, set the USSD callback to
   `https://scamcheck.skywavetech.co.zm/gateway/ussd/?token=<CCSP_GATEWAY_TOKEN>`
   and the inbound SMS callback to `.../gateway/sms/?token=<CCSP_GATEWAY_TOKEN>`.
2. In `/etc/ccsp/ccsp.env`, set `CCSP_USSD_CODE` to the real code and
   `CCSP_SMS_BACKEND` plus the provider's keys. See the README.
3. Add the provider's IP addresses to the `/gateway/` block in the Nginx site and
   uncomment `deny all`.
4. `sudo systemctl restart ccsp`, then dial the code from a phone.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| 502 Bad Gateway | `sudo systemctl status ccsp` and `journalctl -u ccsp -n 50` |
| 400 Bad Request | The address isn't in `CCSP_ALLOWED_HOSTS` |
| Pages have no styling | Run `collectstatic` again; check the `/static/` alias in Nginx |
| 403 on /console/ from the office | Your office range is missing from the `allow` lines |
| CSRF error on forms | `CCSP_CSRF_TRUSTED_ORIGINS` must be the full `https://` address |

## Sharing a server with DIDOps

Only if a separate VM really isn't possible. Everything above applies, with these
differences:

- **Database:** use the PostgreSQL 17 that DIDOps already runs. Steps 1 and 3 are the
  same, but don't install the `postgresql` package. CCSP gets its own `ccsp` role and
  database, and never touches `didops`.
- **Nginx:** add CCSP as a second site. Leave `nginx-did-ops.conf` as it is.
- **Firewall:** this is the real cost. DIDOps allows web traffic from the LAN only.
  CCSP needs 80 and 443 open to everyone, which also exposes the DIDOps site to the
  internet: Nginx answers on the same ports. Restrict the DIDOps site itself by adding
  `allow <LAN range>; deny all;` inside its `server` blocks.
- **Isolation:** the `ccsp` service is sandboxed (it can only write to
  `/var/lib/ccsp`). Also stop it from reaching the PBX or the rest of the LAN:
  `sudo systemctl edit ccsp`, add the lines below, then `sudo systemctl restart ccsp`.
  ```ini
  [Service]
  IPAddressDeny=10.0.0.0/8 172.16.0.0/12 192.168.0.0/16
  IPAddressAllow=localhost
  ```
  This blocks private addresses for CCSP only. It can still reach the internet, for
  SMS providers, and its local database.
- **Resources:** CCSP uses about 300 MB of RAM. DIDOps builds are the heaviest moment;
  avoid running both deploy scripts at once.
