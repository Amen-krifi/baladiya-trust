# n8n workflows (Person D)

Two workflows. `docker compose up` imports and switches both on (see the `n8n-boundary` service).

| File | What it does |
|---|---|
| `baladiya_field_alerts.json` | The backend posts each new field report, anomaly, settlement update and proposal to `POST /webhook/baladiya-events`. n8n checks the `X-Baladiya-Secret` header (401 without it), then writes a French/English alert for what needs a human: a report **outside the worksite radius** (to check, never "fraud"), a **high/critical anomaly**, or a **failed on-chain settlement**. Everything else is only logged. |
| `baladiya_morning_digest.json` | Every day at 07:00 (Africa/Tunis) it signs in **read-only**, counts flagged field reports and open anomalies, and writes a short summary. It only sees the municipality of the account it uses. |

Both end with an **email step that is switched off**. To send real emails, add an SMTP credential in n8n, open the email node, pick the credential and the auditors' address, and enable it.

## Settings (`.env`)

```
N8N_WEBHOOK_SECRET=<long random string>   # shared by backend and n8n
N8N_BACKEND_USERNAME=<read-only account>  # for the digest, e.g. a regional auditor
N8N_BACKEND_PASSWORD=<its password>
```

Without `N8N_WEBHOOK_SECRET`, n8n refuses every alert call. Without `N8N_WEBHOOK_URL` (set in docker-compose), the backend sends nothing.

## Using n8n

* Editor: http://localhost:5678 (the first visit asks you to create the local owner account).
* Run the digest now: open it and click **Execute workflow**, or
  `docker compose exec -e N8N_RUNNERS_BROKER_PORT=5690 n8n-boundary n8n execute --id=BaladiyaDigest01`
* **Editing:** changes made in the UI are overwritten by these files at the next restart. After editing,
  export the workflow (`⋯ → Download`) and replace the file here, keeping its `id`.

Privacy: alerts never contain GPS coordinates, only distances, statuses and public names.
