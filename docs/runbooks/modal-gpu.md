# Runbook: Ballnetz auf einer Modal-GPU (Staging)

Plan und Messung: `docs/plans/modal-gpu.md`. Der CPU-Worker rechnet die Analyse, nur das
Ballnetz läuft auf einer Modal-T4. Ohne Token oder bei Problemen läuft alles wie bisher.

## 1. Einrichten (Lukas, einmalig, etwa 15 Minuten)
Kein Token und kein Passwort in einen Chat, in eine Mail oder ins Repo. Die Werte gehen nur vom
Modal-Dashboard direkt in den Azure Key Vault.

### Modal
1. Auf modal.com anmelden. Du kannst den bestehenden Workspace nehmen; das Training und Staging
   trennt dann die eigene Umgebung.
2. Umgebung anlegen: Settings, Environments, neue Umgebung mit dem Namen `staging`.
3. Ausgabenlimit setzen: Settings, Usage and Billing, Workspace-Limit (Budget / Spend limit) auf
   **20 USD**. Das gilt für den ganzen Workspace, also auch für Trainingsläufe. Ist das Limit
   erreicht, stoppt Modal alle Läufe; die Analyse rechnet dann ohne Ballnetz weiter.
4. Token anlegen: Settings, API Tokens, «New Token». Modal zeigt eine Token-ID (beginnt mit
   `ak-`) und ein Token-Secret (beginnt mit `as-`). Das Fenster offen lassen, bis beide Werte
   im Key Vault sind (das Secret zeigt Modal nur einmal).
5. Datenschutz: das DPA von Modal anfordern bzw. annehmen (Modal Legal, Data Processing
   Agreement, mit den Standardvertragsklauseln). Bis es unterschrieben ist, laufen nur
   Testvideos über Modal, keine Videos von Vereinen.

### Azure Key Vault
Die zwei Secrets legt der nächste Deploy als Platzhalter an (Wert `set-me`).
1. Azure-Portal, Ressourcengruppe `rg-hbeu-stg`, den Key Vault öffnen (Name beginnt mit `kv-`).
2. Secrets, `hb-modal-token-id`, «+ New Version», bei «Secret value» die Token-ID aus Modal
   einfügen, «Create».
3. Dasselbe für `hb-modal-token-secret` mit dem Token-Secret.
4. Meldet das Portal fehlende Rechte: im Key Vault unter Access control (IAM) dir selbst die Rolle
   «Key Vault Secrets Officer» geben und es nochmals versuchen.

### GitHub
Nichts zu tun. Der Deploy-Workflow liest das Modal-Token selbst aus dem Key Vault; ein
GitHub-Secret braucht es nicht.

### Einschalten (Chef-Sitzung)
Deploy-Workflow mit `mode = deploy`, `modal = on` (nur, wenn keine Analyse läuft). Der Workflow:
- setzt am `gpu-worker` `HB_BALL_BACKEND=modal`, `HB_MODAL_ENVIRONMENT=staging`, den Netznamen und
  den Deckel (`modal_budget_usd`, 20), und gibt ihm das Token aus dem Key Vault;
- holt das Ballnetz aus dem Artefakt-Bucket, prüft die SHA-256 und deployt die Modal-App
  `handball-ball` (`apps/ball-modal/app.py`) in die Umgebung `staging`.
Steht im Key Vault noch `set-me`, deployt er die Modal-App nicht und meldet eine Warnung; die
Analysen laufen wie bisher (Grund `modal_unreachable` im Analyse-Protokoll).

## 2. Kontrolle
- Im Ergebnis einer Analyse (Diagnose im Workflow oder Analyse-Protokoll): `ball_model_status`
  `modal`, Ball-Version `modal:ball_hrp1_fp16_u8-...`. Andere Werte nennen den Grund:
  `modal_budget`, `modal_unreachable`, `modal_timeout`, `modal_failed`, `modal_mismatch`, danach
  das, was stattdessen lief (`off`, `too_long_for_cpu`, `yolox`, ...).
- Log-Ereignisse des `gpu-worker`: `modal_ball_started`, `modal_ball_done`, `modal_booked` (USD
  des Laufs und Summe), `modal_budget_alert` (66 % und 100 % des Deckels), `modal_budget_refused`.
- Kosten bei Modal: Dashboard, Usage. Die erste Rechnung zeigt den echten Zuschlag für die Region
  EU; danach `modal_usd_per_hour` (Worker, heute vorsichtig 1.31) anpassen.

## 3. Budget-Zähler
**Der harte Deckel ist das Ausgabenlimit im Modal-Workspace (20 USD, Abschnitt 1).** Der Zähler
im Worker ist die erste Bremse, aber nicht die letzte: geht der Redis verloren (Speicher
gelöscht, neu aufgebaut), beginnt er wieder bei 0. Darum das Limit bei Modal nie höher setzen als
den Deckel im Worker, und nach einem Neuaufbau des Redis die Ausgaben im Modal-Dashboard
nachsehen und den Deckel (`modal_budget_usd`) um das schon Ausgegebene senken.

Redis-Hash `hb:modal:spend` (Job-ID -> USD). Jeder Lauf reserviert vor dem Start den schlimmsten
Fall (Videolänge plus 30 min zu 1.31 USD/h, ein 99-min-Spiel etwa 2.8 USD) und bucht nach dem
Lauf die echte Zeit. Ansehen und eine hängengebliebene Reservierung entfernen (ein Worker, der
mitten im Lauf starb):

    az containerapp exec -g rg-hbeu-stg -n hbeu-stg-redis --command "redis-cli HGETALL hb:modal:spend"
    az containerapp exec -g rg-hbeu-stg -n hbeu-stg-redis --command "redis-cli HDEL hb:modal:spend <job-id>"

Den Deckel heben nur nach Entscheid (Workflow-Variable `modal_budget_usd` in `staging-eu.tfvars`
und das Limit im Modal-Dashboard).

## 4. Ausschalten
Deploy-Workflow mit `modal = off`: der `gpu-worker` rechnet wieder wie bisher (Ballnetz auf der
CPU nur bis 12 min). Die Modal-App bleibt deployt, kostet aber nichts, solange niemand sie ruft.
Für ganz weg: im Modal-Dashboard die App `handball-ball` stoppen und das Token löschen.
