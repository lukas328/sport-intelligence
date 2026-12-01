# Ballnetz auf einer Modal-GPU (hybrider Weg, Staging)

Stand 2026-12-01. Entscheid Lukas: «Für jetzt Modal nehmen, Azure-GPU erst, wenn das Produkt
wirklich steht.» Das Azure-T4-Kontingent ist 0 von 0 (Runbook `docs/runbooks/gpu-kontingent.md`).

## Ziel
Ganze Spiele auf Staging mit Ballnetz, ohne die Laufzeit zu verlängern und für höchstens 20 USD
Modal-Ausgaben bis auf Weiteres. Ohne GPU rechnet der CPU-Worker alles in etwa 1.03 x Videolänge
(ohne Rückennummern); der einzige Engpass ist das Ballnetz (5.4 x auf der CPU, darum `_cpu_gate`
über 12 min).

## Weg
- Der CPU-Worker (`gpu-worker`, Warteschlange «gpu») rechnet wie heute alles ausser dem Ball.
- Mit `HB_BALL_BACKEND=modal` startet er vor dem Beobachtungslauf die Modal-Funktion
  (`HB_MODAL_APP`, `HB_MODAL_FUNCTION`): sie bekommt eine signierte GET-URL des Proxys, eine
  signierte PUT-URL für `analysis/ball_cands.npz`, Netz, Schritt und Breite. Modal bekommt keine
  Schlüssel für Speicher oder DB.
- Die Funktion dekodiert den Proxy, rechnet hrp1 auf jedem 3. Bild bei 1280 px und legt die
  Kandidaten im Format von `observations.npz` ab (`ballnet.save_ball_cands`).
- Nach dem Beobachtungslauf wartet der Worker auf den Aufruf, prüft die Datei (Netz, Schritt,
  Breite, Bildzahl: `ballnet.load_ball_cands`) und setzt sie als Ballkandidaten ein. Danach
  laufen Ballpfad und Ballbesitz wie heute.
- Fallback, immer auf das heutige Verhalten: ohne Modal (Backend `none`, Budget, nicht
  erreichbar) lädt der Worker das Ballnetz wie bisher (auf der CPU nur kurze Videos); scheitert
  Modal erst später (Fehler, Zeitgrenze, falsche Datei), bleibt der YOLOX-Ball, nichts wird neu
  gerechnet. `ball_model_status` sagt, was geschah (`modal`, `modal_budget:off`,
  `modal_timeout:yolox`, ...), die Version des Balls heisst dann `modal:<netz>`.
- Abbruch: endet die Analyse vor dem Ergebnis, bricht der Worker den Modal-Aufruf ab. Der Aufruf
  hat seine eigene Grenze: Videolänge plus 30 min.

Code: `apps/gpu-worker/src/handball_gpu_worker/ballremote.py`, Einstellungen in
`packages/jobkit/handball_jobkit/settings.py` (`ball_backend`, `modal_*`).

## Budget-Wächter
- Ein Redis-Hash `hb:modal:spend` (Job -> USD); der Redis von Staging schreibt ein
  Append-only-File auf Azure Files, der Stand überlebt Neustarts.
- Vor jedem Start bucht der Worker den schlimmsten Fall (Zeitgrenze plus 60 s Start zu
  `HB_MODAL_USD_PER_HOUR`). Passt das nicht mehr unter `HB_MODAL_BUDGET_USD` (20), startet nichts.
  Nach dem Lauf ersetzt er die Reservierung durch die echte Zeit. So hält der Deckel auch, wenn
  ein Lauf hängt.
- Satz vorsichtig 1.31 USD/h (siehe Kosten, Zuschlag 1.75 x), bis die erste Rechnung von Modal
  den echten Zuschlag zeigt.
- Warnungen im Log (`modal_budget_alert`) bei 66 % und 100 %, `modal_budget_refused` bei einer
  Ablehnung. Zweite Sicherung: das Ausgabenlimit von 20 USD im Modal-Workspace.
- Stirbt ein Worker mitten im Lauf, bleibt seine Reservierung stehen (zählt weiter). Aufräumen
  von Hand: Runbook.
- Der harte Deckel ist das Limit im Modal-Workspace: ein verlorener Redis setzt den Zähler auf 0.

## Messung (2026-12-01, Kaggle T4)
Modal ist aus der Cloud-Sitzung nicht erreichbar (der Proxy lässt gRPC nicht durch), darum auf
einer Kaggle-T4 (gleicher Chip), Skript `ml/gpu/ballnet_t4_kaggle.py`. Produkt-Code (BallNet,
BallCandidates mit Worker-Thread, batch 8, jedes 3. Bild), Dekodieren mit PyAV, 5 min
AT_Cup_Feldkirch_Bregenz_2021 als Proxy (1280 px, 25 fps).

| Netz | Zeit für 300 s | x Videolänge | Bilder/s Video |
|---|---|---|---|
| nur Dekodieren | 13 s | 0.04 | |
| hrp1 fp16_u8, 960 px | 146 s | 0.49 | 51 |
| hrp1 fp16_u8, 1280 px | 201 s | 0.67 | 37 |
| hr1 + hrp1, 1280 px | 549 s | 1.83 | 14 |

Die GPU-Zeit ist fast gleich der Gesamtzeit: das Netz ist der Engpass, das Dekodieren nicht.

## Kosten pro 99-min-Spiel
Listenpreis Modal: T4 0.000164 USD/s (0.59 USD/h), CPU 0.047 USD/Kern-h, RAM 0.008 USD/GiB-h;
mit 2 Kernen und 8 GiB 0.75 USD/h. Zuschlag für eine feste Region: 1.15 x (breit) oder 1.75 x
(eng); welche Stufe «eu» ist, sagt die Doku nicht.

| Netz | Rechenzeit inkl. Start | USD bei 1.15 x | USD bei 1.75 x |
|---|---|---|---|
| hrp1, 960 px | 0.88 h | 0.76 | 1.15 |
| hrp1, 1280 px (Entscheid) | 1.19 h | 1.02 | 1.56 |
| hr1 + hrp1, 1280 px | 3.1 h | 2.65 | 4.05 |

Entscheid Chef (2026-12-01): 1280 px ohne Ensemble (laut #203 etwa +6 Punkte Ballhalter). Modal
ist nach rund 70 min fertig, die CPU nach rund 102 min: die Laufzeit des Spiels bleibt. 20 USD
reichen für 12 bis 19 ganze Spiele. Offen: der echte Zuschlag und ob ein Modal-Container gleich
schnell ist (erster Lauf auf Staging).

## Datenschutz
Modal Labs ist eine US-Firma; ohne Angabe laufen Eingaben über us-east. Die Funktion wird mit
`region="eu"` (Container im EWR) und `routing_region="eu-west"` (Dublin) betrieben. Modal sieht
nur den Proxy (flüchtig, kein Volume) und gibt nur Ballkoordinaten zurück. Die Modal-Seiten
nennen kein DPA: vor Kundendaten braucht es DPA und SCC mit Modal, GO_LIVE.md und die
Datenschutzerklärung werden angepasst (PR 3). Bis dahin nur Testvideos.

## PRs
1. Worker: Backend, Budget-Wächter, Fallback, Tests mit Fake-Modal (dieser Plan). Ohne
   `HB_BALL_BACKEND=modal` ändert sich nichts.
2. Modal-App (`apps/ball-modal`): Image, Funktion `ball_cands`, Region EU; Test lokal auf der CPU.
3. Infra und Doku: das Modal-Token im Key Vault (der Workflow liest es von dort, kein
   GitHub-Secret), Variablen am `gpu-worker`,
   `modal deploy` im Workflow, GO_LIVE, Datenschutz, Runbook mit der Anleitung für Lukas.
