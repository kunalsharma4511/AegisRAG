# Deploying to a server

Nothing in this guide has been run yet. Follow it in order and stop at each CHECKPOINT. Placeholders:
`<SERVER_IP>`, `<GITHUB_USER>` (your GitHub name), `<REPO>` (repository name), `<DOMAIN>` (for example chat.example.com).

The server only runs your containers. Postgres stays on Supabase, vectors on Qdrant Cloud, and the models on Vertex AI / Groq.

## Phase 1: Make sure CI has published the images

1. Commit and push the new files (this adds `scripts/create_user.py` to the backend image, which you need on the server).
2. On GitHub, Actions tab: the latest run on `main` must be green, including the `publish` job.
3. On the repository's main page, right side, **Packages** must list `aegisrag-backend` and `aegisrag-frontend`.

CHECKPOINT: both packages exist.

## Phase 2: Create the server

- Ubuntu 24.04 LTS, x86-64.
- Size (estimate from what we saw locally: the API and the worker each hold about 3 GB of models): **at least 8 GB RAM, 16 GB is comfortable**, 4 vCPUs, 60 GB disk.
- Add your SSH public key when the provider asks (or use the password they email you, once).
- Firewall at the PROVIDER level (security group / cloud firewall): allow inbound 22, 80 and 443 only.

CHECKPOINT: from your PC, `ssh root@<SERVER_IP>` (or the user the provider gave you) opens a shell.

## Phase 3: First login and basic hardening

On the server, as root:

```bash
adduser deploy                                   # choose a password, press Enter through the questions
usermod -aG sudo deploy
rsync --archive --chown=deploy:deploy ~/.ssh /home/deploy
```

From a SECOND terminal on your PC, check that the new user works before touching anything else:

```powershell
ssh deploy@<SERVER_IP>
```

Only if that works, on the server (as `deploy`):

```bash
sudo tee /etc/ssh/sshd_config.d/99-hardening.conf <<'CONF'
PermitRootLogin no
PasswordAuthentication no
CONF
sudo systemctl restart ssh
sudo ufw allow OpenSSH && sudo ufw allow 80/tcp && sudo ufw allow 443/tcp && sudo ufw --force enable
sudo apt-get update && sudo apt-get install -y unattended-upgrades
```

(Keep your first terminal open until you have confirmed that a new `ssh deploy@<SERVER_IP>` still works.
Note: Docker bypasses ufw for ports it publishes. That is why this project publishes nothing except Caddy's 80/443.)

## Phase 4: Install Docker

Follow the official instructions for Ubuntu (https://docs.docker.com/engine/install/ubuntu/), "Install using the apt
repository". In short:

```bash
sudo apt-get update && sudo apt-get install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker deploy
```

Log out and back in, then:

```bash
docker run --rm hello-world
docker compose version          # must be 2.24 or newer
```

CHECKPOINT: both commands work without `sudo`.

## Phase 5: Put the code on the server

The repository is private, so give the server a read-only deploy key.

```bash
ssh-keygen -t ed25519 -f ~/.ssh/github_deploy -N "" -C "aegisrag-server"
cat ~/.ssh/github_deploy.pub
```

On GitHub: repository Settings, **Deploy keys**, Add deploy key, paste it, leave "Allow write access" OFF. Then:

```bash
printf 'Host github.com\n  IdentityFile ~/.ssh/github_deploy\n  IdentitiesOnly yes\n' >> ~/.ssh/config
chmod 600 ~/.ssh/config
sudo mkdir -p /opt/aegisrag && sudo chown deploy:deploy /opt/aegisrag
git clone git@github.com:<GITHUB_USER>/<REPO>.git /opt/aegisrag
```

(The first connection asks you to trust github.com: compare the fingerprint with the one GitHub publishes in its docs.)

CHECKPOINT: `ls /opt/aegisrag` shows `backend`, `frontend`, `docker`.

## Phase 6: Configuration (secrets never go through git)

From your PC (PowerShell):

```powershell
scp C:\Users\Kunal\Desktop\AegisRAG\backend\.env deploy@<SERVER_IP>:/opt/aegisrag/backend/.env
ssh deploy@<SERVER_IP> "mkdir -p /opt/aegisrag/secrets"
scp C:\Users\Kunal\Desktop\AegisRAG\secrets\gcp-service-account.json deploy@<SERVER_IP>:/opt/aegisrag/secrets/
```

On the server, edit `backend/.env` (`nano /opt/aegisrag/backend/.env`):

| Setting | Production value |
|---|---|
| `APP_ENV` | `production` (this turns the demo accounts OFF) |
| `JWT_SECRET` | a NEW secret, not the development one: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `JWT_EXPIRE_MINUTES` | `480` |
| `DEMO_PASSWORD` | delete the line |
| `VERTEX_CREDENTIALS_FILE` | delete the line (the compose override sets the in-container path) |

Then:

```bash
cd /opt/aegisrag
chmod 600 backend/.env
sudo chown 10001:10001 secrets/gcp-service-account.json && sudo chmod 400 secrets/gcp-service-account.json   # the container user reads it
cp docker/.env.example docker/.env
nano docker/.env        # add: GHCR_OWNER=<your github name in lower case>   (leave COOKIE_SECURE=false for now)
```

## Phase 7: Pull the images and start

Create a GitHub **personal access token (classic)** with only the `read:packages` scope, then on the server:

```bash
echo "<TOKEN>" | docker login ghcr.io -u <GITHUB_USER> --password-stdin
cd /opt/aegisrag/docker
TAG=latest bash deploy.sh
```

The first start takes a few minutes: the images are large and the API loads its models. The script ends with
`deployed latest: api healthy`. From now on use `./dc.sh` instead of `docker compose` on this server
(`./dc.sh ps`, `./dc.sh logs -f api`).

CHECKPOINT: `./dc.sh ps` shows `api` and `frontend` healthy and `migrate` exited with code 0.

## Phase 8: First test through an SSH tunnel, and create the first admin

```bash
./dc.sh exec api python -m scripts.create_user --email you@yourcompany.com --name "Your Name" --roles admin
```

It asks for a password (12+ characters, mixed case, a digit). Then from your PC:

```powershell
ssh -L 3000:127.0.0.1:3000 deploy@<SERVER_IP>
```

and open http://localhost:3000 in your browser (leave the tunnel window open). Log in. Upload a document and ask a
question. Other users: run `create_user` again with `--roles hr,employee` and so on.

CHECKPOINT: you can log in, upload, and get an answer with citations.

## Phase 9: HTTPS with your domain

1. At your DNS provider, create an `A` record: `<DOMAIN>` pointing to `<SERVER_IP>`. Wait until `nslookup <DOMAIN>` shows it.
2. In `/opt/aegisrag/docker/.env` set `DOMAIN=<DOMAIN>` and `COOKIE_SECURE=true`.
3. `cd /opt/aegisrag/docker && TAG=latest bash deploy.sh`. Caddy requests a certificate by itself.
4. `./dc.sh logs caddy` should say the certificate was obtained. Open https://<DOMAIN>.

After this the app is reachable only through HTTPS.

## Phase 10: Let GitHub deploy for you

1. On your PC create a key used ONLY for deployments (press Enter twice for no passphrase):
   `ssh-keygen -t ed25519 -f $env:USERPROFILE\.ssh\aegis_deploy -C github-actions`
2. Authorize it on the server:
   `type $env:USERPROFILE\.ssh\aegis_deploy.pub | ssh deploy@<SERVER_IP> "cat >> ~/.ssh/authorized_keys"`
3. GitHub, repository Settings, Secrets and variables, Actions, add the secrets:
   `DEPLOY_HOST` (the IP or domain), `DEPLOY_USER` (`deploy`), `DEPLOY_APP_DIR` (`/opt/aegisrag`),
   `DEPLOY_SSH_KEY` (the content of `aegis_deploy`, the PRIVATE file: `Get-Content $env:USERPROFILE\.ssh\aegis_deploy -Raw | Set-Clipboard`),
   `DEPLOY_KNOWN_HOSTS` (the output of `ssh-keyscan -t ed25519 <SERVER_IP>`; check the fingerprint with your provider's console).
4. Settings, Environments, `production`: add yourself as required reviewer.
5. Actions tab, **Deploy**, Run workflow, enter a tag (`latest` or `sha-xxxxxxx`).

Rollback: run Deploy again with the previous tag.

## Phase 11: Before real users

- Backups: Supabase database backups (check the plan), and `docker volume` for uploads (`/var/lib/docker/volumes/..._uploads`).
- Run `python -m scripts.evaluate` against the server before announcing it (it uses demo accounts, so for production
  make a staging copy with `APP_ENV=development`, or adapt the accounts).
- Set a budget alert in Google Cloud, and watch Groq/Vertex quotas.
- Update the server's packages regularly (`unattended-upgrades` handles security fixes).

## Common problems

| Symptom | Likely cause |
|---|---|
| `docker login` / pull says `denied` | token lacks `read:packages`, wrong user, or `GHCR_OWNER` has capital letters |
| `deploy.sh`: api never healthy | `./dc.sh logs api --tail 80` (memory: `Exited 137` needs a bigger server) |
| `permission denied` reading the Google key | `secrets/gcp-service-account.json` must be owned by uid 10001 (Phase 6) |
| login works over the tunnel but not on the domain | `COOKIE_SECURE=true` needs HTTPS to be working first |
| Caddy cannot get a certificate | the DNS record is wrong or not yet propagated, or ports 80/443 are blocked |
| login says too many attempts | the login limit (10 per minute per email); wait a minute |
