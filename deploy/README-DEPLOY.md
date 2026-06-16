# Deploy KRONOS til Oracle Cloud Free Tier

Når dette er gjort, kører https://project-stargate.uk 24/7 fra Oracles server —
din PC kan være slukket.

## Trin 1 — Opret Oracle Cloud-konto (kun dig, ca. 10 min)

1. Gå til https://www.oracle.com/cloud/free/ og klik "Start for free"
2. Brug din e-mail, vælg region **Germany Central (Frankfurt)** eller
   **Sweden Central (Stockholm)** — tættest på Danmark. **Regionen kan ikke
   ændres senere**, og free tier-serveren skal bo i din hjemmeregion.
3. De kræver et betalingskort til verificering — du trækkes IKKE penge,
   medmindre du aktivt opgraderer til betalt konto.

## Trin 2 — Opret serveren (VM)

1. I Oracle-konsollen: **Compute → Instances → Create Instance**
2. Image: **Ubuntu 24.04**
3. Shape: klik "Change shape" → **Ampere → VM.Standard.A1.Flex**
   → vælg **4 OCPU og 24 GB RAM** (det maksimale gratis)
   - Hvis "Out of capacity": prøv et andet Availability Domain eller igen
     senere — det er normalt for free tier.
4. Under SSH keys: vælg "Generate a key pair", **download den private nøgle**
   og gem den som `C:\Users\ghost\.ssh\oracle_kronos.key`
5. Opret, og notér serverens **offentlige IP**.

> Ingen åbne porte nødvendige — Cloudflare-tunnelen ringer selv ud.

## Trin 3 — Upload filer fra din PC (PowerShell)

```powershell
$IP  = "DIN.SERVER.IP"
$KEY = "$env:USERPROFILE\.ssh\oracle_kronos.key"

# Appen (uden tunge/lokale mapper)
ssh -i $KEY ubuntu@$IP "mkdir -p ~/kronos-upload ~/.cloudflared"
scp -i $KEY -r `
  C:\Users\ghost\777kronos888\kronos `
  C:\Users\ghost\777kronos888\webui `
  C:\Users\ghost\777kronos888\config `
  C:\Users\ghost\777kronos888\deploy `
  C:\Users\ghost\777kronos888\server.py `
  C:\Users\ghost\777kronos888\main.py `
  C:\Users\ghost\777kronos888\requirements.txt `
  C:\Users\ghost\777kronos888\*.json `
  ubuntu@${IP}:~/kronos-upload/

# Cloudflare-tunnelens nøgler (så project-stargate.uk peger på serveren)
scp -i $KEY C:\Users\ghost\.cloudflared\config.yml `
            C:\Users\ghost\.cloudflared\*.json `
            C:\Users\ghost\.cloudflared\cert.pem `
            ubuntu@${IP}:~/.cloudflared/
```

## Trin 4 — Kør opsætningen på serveren

```powershell
ssh -i $KEY ubuntu@$IP
```

Derefter på serveren:

```bash
cp ~/kronos-upload/deploy/env.example ~/kronos-upload/.env
nano ~/kronos-upload/.env        # udfyld API-nøglerne
bash ~/kronos-upload/deploy/setup-server.sh
```

## Trin 5 — Sluk tunnelen på din PC

Når serveren svarer på https://project-stargate.uk, skal din PC ikke længere
køre tunnelen (ellers slås de to om domænet):

```powershell
taskkill /F /IM cloudflared.exe
```

`desktop.py` på PC'en starter kun tunnelen, hvis config.yml findes — omdøb
`C:\Users\ghost\.cloudflared\config.yml` til `config.yml.bak`, så lokal-appen
stadig virker uden at kapre domænet.

## Bemærkninger

- **Lokale agenter**: claude-code, codex og qwen-local kører på din PC og
  følger ikke automatisk med. Serveren har 24 GB RAM, så Ollama med
  qwen2.5-coder:7b KAN installeres derovre senere (`curl -fsSL
  https://ollama.com/install.sh | sh && ollama pull qwen2.5-coder:7b`).
  Cloud-agenterne (NVIDIA, Google, Groq, Mistral) virker med det samme.
- Genstart appen: `sudo systemctl restart kronos`
- Se logs: `journalctl -u kronos -f`
