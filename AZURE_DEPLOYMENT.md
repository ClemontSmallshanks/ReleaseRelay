# Deploy ReleaseRelay on Azure Ubuntu

This guide runs one ReleaseRelay backend behind Caddy on an Ubuntu VM. Reviewers open an authenticated HTTPS dashboard in their browser. Only operators need SSH access. The examples use `relay.example.com`, the Azure SSH user `azureuser`, and a checkout named `ReleaseRelay`. Substitute your domain and addresses.

## 1. Create the Ubuntu VM

In the Azure portal, open **Virtual machines** → **Create** → **Azure virtual machine**. Choose your subscription and a dedicated resource group, such as `releaserelay-rg`. Give the VM a name, such as `releaserelay-vm`, and choose a region convenient for the studio. Select **Ubuntu Server 24.04 LTS – x64 Gen2**, **SSH public key** authentication, and a static **Standard** public IPv4 address. Use a persistent OS disk for Docker, such as a 32 GiB Standard SSD LRS disk, and record the public IP. Set **Public inbound ports** to **None** and add the rules in step 3 before connecting. [Azure VM portal quickstart](https://learn.microsoft.com/en-us/azure/virtual-machines/linux/quick-create-portal?tabs=ubuntu)

To supply your own public key, create it on your computer and paste the contents of the `.pub` file in the portal.

```bash
ssh-keygen -t ed25519 -f ~/.ssh/releaserelay_azure -C releaserelay-azure
cat ~/.ssh/releaserelay_azure.pub
```

## 2. Choose an inexpensive VM size

Start with a burstable size such as `Standard_B2ls_v2` (2 vCPUs, 4 GiB RAM) if available in your region. This leaves room for Node and Python image builds, in addition to the running services and scrypt password verification. Compare Linux pay-as-you-go rates and confirm regional availability and quota before creating the VM. Budget for the OS disk and public IP as well as compute. [Azure Bsv2 VM sizes](https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/general-purpose/bsv2-series) · [Azure pricing calculator guide](https://learn.microsoft.com/en-us/azure/cost-management-billing/costs/pricing-calculator)

## 3. Configure the network security group

Open the VM’s networking settings and add these inbound rules to its network security group. Replace `ADMIN_PUBLIC_IP` with the public IP of your operator machine or use your trusted network’s CIDR.

| Priority | Protocol | Destination port | Source | Action |
| --- | --- | --- | --- | --- |
| 100 | TCP | 22 | `ADMIN_PUBLIC_IP/32` | Allow |
| 110 | TCP | 80 | Internet | Allow |
| 120 | TCP | 443 | Internet | Allow |

Leave port 8000 closed. If a subnet NSG or host firewall is also configured, allow the same traffic there. Leave outbound DNS and HTTPS available for Docker registries, ACME, YouTube, Discord and Telegram. [Azure network security groups](https://learn.microsoft.com/en-us/azure/virtual-network/network-security-groups-overview)

## 4. Connect through SSH

On your computer, replace `VM_PUBLIC_IP` with the Azure VM’s public address. Verify the server’s SSH host key before accepting it.

```bash
ssh -i ~/.ssh/releaserelay_azure azureuser@VM_PUBLIC_IP
```

[Connect to an Azure Linux VM](https://learn.microsoft.com/en-us/azure/virtual-machines/linux-vm-connect)

## 5. Install Docker Engine and Compose

Run these commands on the Ubuntu VM using Docker’s official apt repository. Deployment commands use `sudo` because access to the Docker daemon is privileged. [Docker Engine on Ubuntu](https://docs.docker.com/engine/install/ubuntu/)

```bash
sudo apt update
sudo apt install -y ca-certificates curl git python3
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF_DOCKER
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && printf '%s' "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF_DOCKER
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker compose version
```

## 6. Clone ReleaseRelay

Clone a revision containing `docker-compose.prod.yml` and `Caddyfile`. Use the same checkout directory or explicit Compose project name on future updates so Compose reuses the same volumes.

```bash
git clone https://github.com/ClemontSmallshanks/ReleaseRelay.git
cd ReleaseRelay
```

## 7. Configure the environment

For a fresh installation, create a private `.env` containing a new Fernet key. If you are moving an installation, securely copy its existing `.env` and restore its data before first startup. Keep the original `RELEASERELAY_SECRET_KEY` so saved Discord and Telegram credentials remain decryptable. When switching an existing Compose installation on the same VM, use the same directory and project name and stop the local stack with `sudo docker compose down` before starting the public stack. Compose retains the named data volume when you omit `-v`.

```bash
python3 scripts/generate-env.py  # Run only for a fresh installation.
chmod 600 .env
python3 scripts/hash-admin-password.py
nano .env
```

The password script asks for a strong password of at least 16 characters and outputs the `RELEASERELAY_ADMIN_PASSWORD_HASH=...` line. Paste that line into `.env`, then add or update these entries.

```dotenv
RELEASERELAY_DOMAIN=relay.example.com
RELEASERELAY_ACME_EMAIL=operator@example.com
RELEASERELAY_ADMIN_USERNAME=studio-admin
```

Keep `.env` private and out of Git. The production Compose file enables public mode and uses the configured domain as the default allowed hostname and HTTPS origin. Optional `RELEASERELAY_ALLOWED_HOSTS` and `RELEASERELAY_ALLOWED_ORIGINS` accept comma-separated explicit values. The supplied Caddy configuration serves one public domain. If its private bridge subnet conflicts with the VM’s networking, set `RELEASERELAY_PROXY_SUBNET` and `RELEASERELAY_CADDY_IP` to an unused subnet and one address inside it.

## 8. Configure the custom domain

At your DNS provider, create an **A** record for `relay.example.com` pointing to the VM’s static public IPv4 address. Use DNS-only mode for this setup so Caddy sees the reviewer’s connection IP directly. Remove any stale AAAA record unless you also configured working IPv6. Verify the name from another machine once DNS has propagated.

```bash
getent ahostsv4 relay.example.com
```

## 9. Enable HTTPS

Caddy obtains and renews a public certificate automatically when DNS resolves to the VM and TCP ports 80 and 443 are reachable. Caddy redirects HTTP to HTTPS and stores certificate state in the persistent `caddy-data` volume. If you use a different reverse proxy, terminate HTTPS there, preserve the allowed Host header, overwrite client-supplied forwarding headers with `X-Forwarded-Proto: https` and a single verified client IP in `X-Forwarded-For`, and configure the application to trust only that proxy’s socket IP via `RELEASERELAY_TRUSTED_PROXIES`. Keep the backend private. [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https) · [Caddy reverse proxy](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)

## 10. Start and verify the application

From the checkout on the VM, validate and start the production stack.

```bash
sudo docker compose -f docker-compose.prod.yml config --quiet
sudo docker compose -f docker-compose.prod.yml run --rm --no-deps --entrypoint caddy \
  caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo docker compose -f docker-compose.prod.yml up -d --build
sudo docker compose -f docker-compose.prod.yml ps
sudo docker compose -f docker-compose.prod.yml logs --tail=100 releaserelay caddy
```

From another machine, verify the redirect, the public health response `{"status":"ok"}`, and HTTP 401 on an administrative endpoint without a session.

```bash
curl -I http://relay.example.com/
curl -fsS https://relay.example.com/api/health
curl -i https://relay.example.com/api/dashboard
```

Open `https://relay.example.com` and verify sign-in, dashboard access, and sign-out. Share the URL and the administrator credentials privately with trusted reviewers. The single account has full administrative access, including the ability to send announcements. To rotate the password after a review, generate a new hash, replace it in `.env`, and run `sudo docker compose -f docker-compose.prod.yml up -d --force-recreate releaserelay`. Existing sessions end when ReleaseRelay restarts.

If HTTPS fails, inspect the Caddy logs, confirm public DNS and the network rules, and check for an unrelated service already using ports 80 or 443. If startup fails, check the environment configuration and confirm that only one instance uses the SQLite volume.

## 11. Update after future Git pushes

Back up the database as described below, then pull the published revision and rebuild. The update retains the named volumes and `.env` and may cause a short interruption.

```bash
cd ~/ReleaseRelay
git pull --ff-only
sudo docker compose -f docker-compose.prod.yml up -d --build
sudo docker compose -f docker-compose.prod.yml ps
```

If the update changes `Caddyfile`, recreate the proxy so it reads the updated file. Pull the current Caddy image when applying proxy security updates.

```bash
sudo docker compose -f docker-compose.prod.yml pull caddy
sudo docker compose -f docker-compose.prod.yml up -d --no-deps --force-recreate caddy
```

## 12. Back up the database

This backup stops ReleaseRelay briefly for a consistent copy of the entire SQLite data directory. Run it from the checkout. The subshell restarts the application even if archiving fails. The archive includes SQLite files and any existing migration backups.

```bash
(
  umask 077
  mkdir -p "$HOME/releaserelay-backups" || exit 1
  backup="$HOME/releaserelay-backups/relay-data-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
  sudo docker compose -f docker-compose.prod.yml stop releaserelay || exit 1
  trap 'sudo docker compose -f docker-compose.prod.yml start releaserelay' EXIT
  sudo docker compose -f docker-compose.prod.yml run --rm --no-deps -T \
    --user 0 --entrypoint tar releaserelay -C /data -czf - relay > "$backup" || exit 1
  tar -tzf "$backup"
)
```

Store a protected copy off the VM. Back up the original Fernet key separately and securely. Test restores against an isolated stopped instance before relying on the backup. The named volume survives container rebuilds, but remains on the VM’s disk.

## 13. Monitor Azure costs

Open **Cost Management** → **Cost analysis** and filter to the ReleaseRelay resource group. Under **Budgets**, create a monthly budget and configure actual and forecast alerts to an operator email. Review compute, disk, public IP, outbound data, and any optional monitoring or backup services. Budget alerts inform you about spending. They do not stop resources. Disks and public IPs can continue to incur charges while a VM is deallocated. [Azure budget and alert setup](https://learn.microsoft.com/en-us/azure/cost-management-billing/costs/tutorial-acm-create-budgets)

## Operational limits

Run a single worker on a single VM with a local persistent disk. Session state and login throttling are in memory and reset when the application restarts. Sessions expire eight hours after login. The stock Caddy configuration expects a direct public connection. A CDN or load balancer in front of Caddy needs its own trusted-proxy and client-IP configuration. Each reviewer with the shared account has access to all workspaces and administrative actions. Interactive API documentation is available in local mode. Public mode serves the OpenAPI schema to signed-in administrators.
