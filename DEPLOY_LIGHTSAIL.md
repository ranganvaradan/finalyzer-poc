# Deploying Finalyzer-Lite on AWS Lightsail

Two paths, pick one:

- **Path A — Lightsail Instance** (Linux VM + Docker): cheapest (~$5/mo), SSH access, simplest for a POC. **Recommended.**
- **Path B — Lightsail Container Service**: managed, no SSH, better for scaling later.

Prerequisites for either path:
- AWS account with billing enabled.
- Decision on your Anthropic setup — if you just want to show the POC, stay on `LLM_MODE=mock` (no API key needed). For live Claude narratives, have a **rotated** Anthropic key ready.

---

## Path A — Lightsail Instance (recommended)

### A1. Create the instance

1. Go to https://lightsail.aws.amazon.com → **Create instance**.
2. **Instance location**: pick your nearest region (e.g. Mumbai `ap-south-1`).
3. **Platform**: Linux/Unix.
4. **Blueprint**: **OS Only → Ubuntu 22.04 LTS**.
5. **Instance plan**: **$5/month** (1 GB RAM, 1 vCPU, 40 GB SSD) is enough for this POC.
6. **Instance name**: `finalyzer-poc`.
7. Click **Create instance**. Wait ~30 seconds for it to turn `Running`.

### A2. Open the HTTP port

1. Open the instance → **Networking** tab.
2. Under **IPv4 Firewall**, click **Add rule**:
   - Application: **Custom**
   - Protocol: **TCP**
   - Port: **8000**
   - Source: **Any IPv4 address** (or restrict to your IP).
3. **Save**.

### A3. Attach a static IP (optional but recommended)

1. Lightsail home → **Networking** → **Create static IP**.
2. Attach it to `finalyzer-poc`. This keeps the IP stable across reboots. Free while attached.

### A4. SSH in and install Docker

Click **Connect using SSH** in the Lightsail console (browser SSH), or download the default key and use your own terminal. Then:

```bash
# Update + install Docker + compose plugin
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg git
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
  https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin

# Let ubuntu user run docker without sudo (log out and back in once)
sudo usermod -aG docker ubuntu
newgrp docker
```

### A5. Clone, configure, run

```bash
git clone https://github.com/ranganvaradan/finalyzer-poc.git
cd finalyzer-poc

# Configure env — stay in mock mode for a free/deterministic demo.
cp .env.example .env
# To enable live Claude narratives, edit .env and set:
#   LLM_MODE=claude
#   ANTHROPIC_API_KEY=sk-ant-...

# Build image + start the app container in the background
docker compose up -d --build
```

First build takes 2-3 min. Check logs:

```bash
docker compose logs -f app
# You should see "Uvicorn running on http://0.0.0.0:8000"
```

### A6. Verify + try the API

From your laptop (replace `<PUBLIC_IP>` with the Lightsail public or static IP):

```bash
curl http://<PUBLIC_IP>:8000/health
# {"status":"ok"}

curl -X POST http://<PUBLIC_IP>:8000/run/TVS/Mar25 | jq '.quality'
# Should show 12/12 quality checks PASS
```

Interactive Swagger UI: http://<PUBLIC_IP>:8000/docs

### A7. (Optional) Custom domain + HTTPS

1. Point your domain's A record at the Lightsail static IP.
2. On the instance:
   ```bash
   sudo apt-get install -y nginx certbot python3-certbot-nginx
   sudo tee /etc/nginx/sites-available/finalyzer > /dev/null <<'EOF'
   server {
     server_name finalyzer.example.com;
     location / { proxy_pass http://127.0.0.1:8000; proxy_set_header Host $host; }
   }
   EOF
   sudo ln -s /etc/nginx/sites-available/finalyzer /etc/nginx/sites-enabled/
   sudo nginx -t && sudo systemctl reload nginx
   sudo certbot --nginx -d finalyzer.example.com
   ```
3. Open **port 80 + 443** in the Lightsail firewall; you can close port 8000 afterwards.

### A8. Updating the app

```bash
cd ~/finalyzer-poc
git pull
docker compose up -d --build
```

### A9. Stopping / tearing down

```bash
docker compose down                    # stop app
docker compose down -v                 # stop + delete volumes (loses SQLite DB)
```
Or delete the whole instance from the Lightsail console.

---

## Path B — Lightsail Container Service (managed)

Good if you don't want to manage a VM. No SSH, ~$7+/mo.

### B1. Build + push the image to Lightsail

On your **laptop** (needs AWS CLI + Lightsail plugin):

```bash
# One-time install of the Lightsail control plugin:
# https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-install-software.html
aws configure              # set keys + region
aws lightsail create-container-service \
    --service-name finalyzer --scale 1 --power nano

# Wait until service is READY:
aws lightsail get-container-services --service-name finalyzer \
    --query 'containerServices[0].state'

# Build + push:
cd finalyzer-poc
docker build -t finalyzer-poc:latest .
aws lightsail push-container-image \
    --service-name finalyzer --label app --image finalyzer-poc:latest
# Outputs something like ":finalyzer.app.1"
```

### B2. Deploy

Create `deploy.json` (replace the image tag with what `push-container-image` printed):

```json
{
  "containers": {
    "app": {
      "image": ":finalyzer.app.1",
      "ports": { "8000": "HTTP" },
      "environment": {
        "LLM_MODE": "mock"
      }
    }
  },
  "publicEndpoint": {
    "containerName": "app",
    "containerPort": 8000,
    "healthCheck": { "path": "/health" }
  }
}
```

For live Claude, store the key as a Lightsail container-service "secret" (console → Container services → finalyzer → Secrets) and reference it via `"ANTHROPIC_API_KEY": "${SECRET_ANTHROPIC_API_KEY}"` in `environment`.

Deploy:

```bash
aws lightsail create-container-service-deployment \
    --service-name finalyzer --cli-input-json file://deploy.json
```

Check status:

```bash
aws lightsail get-container-services --service-name finalyzer \
    --query 'containerServices[0].{state:state,url:url}'
```

Once state is `RUNNING`, Lightsail gives you an HTTPS URL like `https://finalyzer.<hash>.<region>.cs.amazonlightsail.com`. Open `/docs` on it for Swagger.

### B3. Teardown

```bash
aws lightsail delete-container-service --service-name finalyzer
```

---

## Sizing notes

- **Instance $5 tier** is sufficient for the POC (1 entity, 1 period, mock LLM). Upgrade to **$10 (2 GB)** if you turn on Claude narratives and want headroom for PDF extraction later.
- **SQLite** (default) is fine for a single-instance POC. For multi-tenant or HA, flip to Postgres by:
  1. Starting the `postgres` profile: `docker compose --profile postgres up -d --build`
  2. Setting `DATABASE_URL=postgresql+psycopg2://finalyzer:finalyzer@postgres:5432/finalyzer` in `.env`.
- **Lightsail Container Service** has no persistent filesystem — SQLite data will reset on redeploy. For stateful runs on the Container Service, move to Postgres (use an external Lightsail Database) or stick to Path A.

## Troubleshooting

- `Port 8000 not reachable` → check the Lightsail **IPv4 Firewall** (step A2).
- `docker compose up` fails with `permission denied` → you skipped `newgrp docker` (step A4). Log out + back in and retry.
- App returns 500 on `/run/TVS/Mar25` → check `docker compose logs app`. Common cause: `LLM_MODE=claude` without a valid `ANTHROPIC_API_KEY`.
- Image build is slow → first build pulls base layers. Subsequent `docker compose up -d --build` are much faster thanks to layer caching.
