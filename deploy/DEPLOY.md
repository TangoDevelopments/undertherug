# Deploying the private beta

One small Linux server (Ubuntu 24.04, 1-2 GB RAM, ~$5-12/month: Hetzner, DigitalOcean, Vultr) runs `utr serve`
on 127.0.0.1; a Cloudflare Tunnel puts it on https://undertherug.io. No inbound ports, no certificates to manage.

## 1. Server
- Create the server with SSH-key login only. Then:
  ```
  sudo apt update && sudo apt install -y python3 python3-venv
  sudo useradd --system --create-home --home-dir /opt/undertherug utr
  ```
- Firewall: allow SSH only (`sudo ufw allow OpenSSH && sudo ufw enable`). The tunnel needs no open ports.

## 2. Code and data (from your Mac)
Copy the project **without** private files:
```
rsync -av --exclude .venv --exclude '__pycache__' --exclude /validation/ --exclude /private/ --exclude /design/ \
  --exclude '*.local.*' --exclude /docs/design/ --exclude '/out*.json' --exclude '/*.txt' --exclude beta_usage.sqlite ./ SERVER:/tmp/undertherug/
```
On the server: `sudo rsync -a /tmp/undertherug/ /opt/undertherug/ && sudo chown -R utr:utr /opt/undertherug`, then
`sudo -u utr python3 -m venv /opt/undertherug/.venv && sudo -u utr /opt/undertherug/.venv/bin/pip install -e /opt/undertherug`.

- `.utr_cache.sqlite` (public on-chain data only) can come along so the first lookups of known wallets are warm.
- `reports/` is the KOL list testers browse (`utr refresh` output).
- Never copy `validation/` (your ground truth), `private/` or the `*.local.*` files. Copy the ones the server needs
  (`config.local.toml`, `beta.local.toml`, `public_exclude.local.txt`, `red_flags.local.txt`) one by one.

## 3. Secrets and invites
- `sudo install -m 600 deploy/undertherug.env.example /etc/undertherug.env`, then edit it: API keys + `UTR_SECRET`.
- `beta.local.toml` in /opt/undertherug (copy `beta.example.toml`): one random code per tester. Mark yours `admin = true`.
  Edits apply on the next request; removing a line revokes that tester.

## 4. Run it
```
sudo cp /opt/undertherug/deploy/undertherug.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now undertherug
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8765/login     # expect 200
```

## 5. Cloudflare Tunnel
Dashboard route (simplest): Zero Trust -> Networks -> Tunnels -> Create a tunnel -> Cloudflared, run its
`sudo cloudflared service install <token>` on the server, then add a public hostname: domain `undertherug.io`, type
**HTTP**, URL **`127.0.0.1:8765`** (not `localhost`: on Ubuntu it can resolve to IPv6 `::1`, where the app isn't
listening, and Cloudflare shows a 502), and under HTTP Settings set **HTTP Host Header** to `undertherug.io` (the app
only accepts sign-ins from its own site name). The CLI route below does the same with `deploy/cloudflared.yml`.
```
# install cloudflared (see Cloudflare's docs for the current package), then:
cloudflared tunnel login                       # opens a link: pick undertherug.io
cloudflared tunnel create undertherug          # writes the tunnel credentials JSON
cloudflared tunnel route dns undertherug undertherug.io
sudo mkdir -p /etc/cloudflared && sudo cp ~/.cloudflared/*.json /etc/cloudflared/undertherug.json
sudo cp /opt/undertherug/deploy/cloudflared.yml /etc/cloudflared/config.yml
sudo cloudflared service install && sudo systemctl enable --now cloudflared
```
Open https://undertherug.io: the sign-in page should load.

## 6. Running it
- Logs: `journalctl -u undertherug -f`. Restart after a code update: `sudo systemctl restart undertherug`.
- Who looked up what: `beta_usage.sqlite` (tables `usage`, `log`).
- Credits: each new lookup of a big KOL costs ~450-600 Helius calls cold; with 5 lookups/day for 10 testers
  that's up to ~30k calls/day, so size `daily_lookups` to your Helius plan.
- Refresh the KOL list on the server (loads the keys as root, then runs as the app user):
  ```
  cd /opt/undertherug && sudo bash -c 'set -a; . /etc/undertherug.env; set +a; \
    exec sudo -E -u utr .venv/bin/utr refresh reports/kols.txt --config config.local.toml --out reports'
  ```

## 7. Updating the code later

**Normal way: copy only the files you changed**, after the owner said yes to deploying. For each file (here `static/app.js`),
from the project folder, with SERVER = the address in `private/memory/beta-deployment.md`:
```
F=undertherug/static/app.js; N=myfix-$(date -u +%Y%m%d-%H%M)
ssh tango@SERVER "sudo cat /opt/undertherug/$F" | diff - $F        # only your own change should show
ssh tango@SERVER "mkdir -p ~/backups/$N/$(dirname $F) && sudo cat /opt/undertherug/$F > ~/backups/$N/$F"
scp $F tango@SERVER:/tmp/deploy.new
ssh tango@SERVER "sudo install -o utr -g utr -m 644 /tmp/deploy.new /opt/undertherug/$F"
ssh tango@SERVER "sudo systemctl restart undertherug; sleep 3; curl -s -o /dev/null -w '%{http_code} %{time_total}\n' http://127.0.0.1:8765/; sudo journalctl -u undertherug -n 30 --no-pager"
```
- Expect 200 in well under a second; then open /kols and the page you changed.
- If the change touches a database (`beta_usage.sqlite`, `watch.sqlite`, `runners.sqlite`), back it up first:
  `sudo sqlite3 DB ".backup FILE"`, or python's `sqlite3` backup; a plain copy of a live database can be broken.
- **Roll back**: `sudo install` the file from `~/backups/$N/` the same way and restart.
- `buildlog/posts.md`, its images and `jabs/posts.md` need no restart.
- Backups before 2026-12-23 are in the server's /tmp, which is emptied on every reboot and after 30 days.

The full copy below ships everything in the checkout,
other sessions' unfinished work included: use it only when all of it is meant to go live.

Copies only the code, so the server's cache, KOL list, invites and usage log are left alone. On the Mac:
```
cd ~/Documents/UnderTheRug && rsync -avz --exclude __pycache__ undertherug deploy tango@SERVER:~/undertherug-code/
```
On the server:
```
sudo rsync -a --exclude __pycache__ ~/undertherug-code/undertherug/ /opt/undertherug/undertherug/ && \
  sudo rsync -a ~/undertherug-code/deploy/ /opt/undertherug/deploy/ && sudo chown -R utr:utr /opt/undertherug && \
  sudo systemctl restart undertherug && sleep 2 && curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8765/
```
Expect `200`. No reinstall is needed (the app is installed in editable mode); signed-in testers stay signed in.

## 8. Alerts (saved clusters, live trades, Telegram)

1. **Telegram bot** (optional): in Telegram, message @BotFather, send `/newbot`, pick a name and a username ending in
   `bot` (e.g. `UnderTheRugAlertsBot`). It replies with a token.
2. **Secrets**: `sudo nano /etc/undertherug.env` and add
   `UTR_PUBLIC_URL=https://undertherug.io`, `UTR_HELIUS_WEBHOOK_SECRET=<32+ random characters>` and
   `TELEGRAM_BOT_TOKEN=<token>`. Make the secret with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`.
3. **Restart**: `sudo systemctl restart undertherug`, then `journalctl -u undertherug -n 5` should say
   "alerts: live trades via Helius webhook; Telegram bot on".
4. **Cloudflare**: Helius posts to `https://undertherug.io/hooks/helius` from its servers. If Bot Fight Mode or a WAF
   rule challenges bots, add a skip rule for that path (Security > WAF > Custom rules: URI Path equals
   `/hooks/helius` -> Skip). Otherwise deliveries fail and Helius disables the webhook.

**Admin bot** (optional, a second bot for you only): @BotFather > `/newbot` again (e.g. `UnderTheRugAdminBot`; it
must be a different bot from the alerts one), add `TELEGRAM_ADMIN_BOT_TOKEN=<its token>` to `/etc/undertherug.env`,
restart, and the log says "admin bot: on" then "admin bot @... is polling". On /admin press "Connect @..." and Start in
Telegram. Optional in @BotFather: `/setcommands` with `stats - the numbers`, `waitlist - top of the line`,
`today - Today's three`, `stop - stop sending here`.

The first saved cluster creates one Helius webhook (100 credits); each change to the watched list re-syncs it at
most once a minute (100 credits each). Every delivered transaction costs 1 credit: an active KOL's cluster is
roughly 1,000-1,500 events a day (~30-45k credits a month). Saved clusters live in `/opt/undertherug/watch.sqlite`.

## 9. Open sign-up: email codes via Resend
Telegram sign-up works as soon as `TELEGRAM_BOT_TOKEN` is set (section 8). For email codes:
1. Make a Resend account (resend.com), then **Domains -> Add domain**: `undertherug.io`.
2. Add the DNS records Resend shows (SPF/MX and DKIM on a `send.` / `resend._domainkey` name; a DMARC TXT is
   recommended) in Cloudflare **DNS** as "DNS only" (grey cloud). Wait until Resend shows **Verified**.
3. **API Keys -> Create**: permission "Sending access", domain undertherug.io. Copy it once.
4. `sudo nano /etc/undertherug.env` and set:
   ```
   UTR_SMTP_HOST=smtp.resend.com
   UTR_SMTP_PORT=465
   UTR_SMTP_USER=resend
   UTR_SMTP_PASSWORD=<the API key>
   UTR_MAIL_FROM="UnderTheRug <login@undertherug.io>"
   UTR_SIGNUPS_PER_DAY=200
   ```
5. `sudo systemctl restart undertherug`; the log line `sign-up: Telegram, email codes; up to 200 new accounts a day`
   confirms it. Sign up once with a real address to check delivery (and the spam folder).
Free tier: 100 mails a day, 3,000 a month.

### Telegram Login (one tab)
1. In Telegram, open @BotFather -> `/setdomain` -> pick the alerts bot -> send `undertherug.io`.
2. Add `UTR_TG_LOGIN=1` to /etc/undertherug.env and `sudo systemctl restart undertherug`.
3. Check: on the landing page, Continue with Telegram goes to oauth.telegram.org in the same tab and comes back signed in.
Unset it (and restart) to go back to the Start-the-bot flow.

## 10. Crypto payments (USDC / SOL on Solana)
Payments go straight to a Solana wallet of yours and are checked on-chain with Helius (README "Crypto payments").
1. Make a **new wallet used only for payments** (Phantom/Solflare). Only its public address goes on the server; the
   seed phrase never does. Send it a little USDC once so its USDC account exists (optional: the first payment
   creates it).
2. `sudo nano /etc/undertherug.env` and add `UTR_PAY_WALLET=<the address>`. HELIUS_API_KEY is already there;
   CMC_API_KEY is needed for SOL quotes.
3. `sudo systemctl restart undertherug`; the log line `payments: USDC/SOL to Abcd…wxyz, checked with Helius`
   confirms it. Then pay yourself 1 month of Detective from a test account with real USDC (Detective, 1 month: $4.99) and check:
   /plan says "Detective until ...", /admin Payments shows it, and the admin bot sent a message.
Unset `UTR_PAY_WALLET` (and restart) to switch the checkout off; paid plans keep their end dates.

## 11. Share cards (Pillow) and public reports

Every saved report opens at `/w/<address>` for everyone, and each gets a share card drawn on the server
(`sharecard.py`, README "Every report is public"). The cards need Pillow, the app's only non-stdlib package
(~12 MB in the venv). Once, on the server:
```
sudo -u utr /opt/undertherug/.venv/bin/pip install "pillow>=11"
sudo -u utr /opt/undertherug/.venv/bin/python -c "from undertherug import sharecard; print(sharecard.available())"
```
Expect `True` (Pillow's FreeType reads the site's woff2 fonts as they are). Then deploy the code (section 7) and
restart. A minute after the restart the app draws a card for every saved report, one at a time with a short pause
(~0.3 s each on the e2-small; the log says `share cards: checked/drew N in S s`). Without Pillow everything still
works and report links use the site's default preview.

Before deploying, check `/opt/undertherug/public_exclude.local.txt` lists every wallet of yours: those never get a
public page or a card (signed-out visitors see "not scanned yet").

