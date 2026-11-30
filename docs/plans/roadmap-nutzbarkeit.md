# Roadmap Nutzbarkeit (Stand 30.11.2026)

Ziel: Bis zum Prüfpunkt um den 14.12. wissen, ob das Produkt für einen Trainer nutzbar ist. Lizenzen
sind bis dahin zurückgestellt (Entscheid von Lukas, `docs/OPEN_QUESTIONS.md`). Reihenfolge: zuerst
alles, was ohne Azure-GPU geht; dann die GPU, sobald Microsoft das Kontingent freigibt; dann messen
und entscheiden.

## Die vier Kriterien des Prüfpunkts

| # | Kriterium | Heute | Hauptweg |
|---|---|---|---|
| 1 | Ganzes Spiel innert 2 h analysiert | etwa 4.7 h (2 vCPU) | Phase A1, sonst GPU |
| 2 | ≥ 85 % der Würfe gefunden, ≥ 50 % der Wurf-Vorschläge echt | 84.5 % / 24.8 % (Endtest) | Phase A2 |
| 3 | Tore ≥ 90 % richtig (Einblendung oder Bestätigung) | 75 %, mit TV-Einblendung 10/10 | A2, Spielbericht |
| 4 | Ballbesitz ≥ 85 % der Sekunden richtig | 76.6 % (Dev) | A3 |

## Phase A: ohne Azure-GPU (jetzt bis 7.12.)

Rechnen nur auf der CPU und auf Kaggle (GPU etwa 30 h pro Woche, geteilt).

1. **Laufzeit (Audit):**
   - YOLOX mit 640 x 384 bei 16:9: 38 % weniger Detektionszeit, Kandidaten auf Dev gleich (PR folgt).
   - Messen, was das Produkt ohne Rückennummern verliert. Leidet nur «wer ist wer», sind die Nummern
     auf der CPU standardmässig aus (Torschützen aus dem Spielbericht, Spieler aus dem Kader). Dann
     etwa 0.8 x Videolänge, ein Spiel in gut 1.3 h.
2. **Abschluss-Klassifikator (neue Fachsitzung):** Die Wurf-Kandidaten sehen bis heute nur
   Kameraschwenk und Spielerbewegung, nie das Bild. Ein kleines Videomodell schaut jeden Kandidaten
   als Clip an (Wurf ja/nein, Tor/gehalten/daneben). Labels aus den offiziellen Spielberichten und den
   Dev-Marken, Training auf Kaggle. Vorrang beim Kaggle-GPU-Kontingent in dieser Woche.
3. **Ballnetz (Analyse):** Zuerst die vorhandenen Netze ohne Training messen (hrp1, hr1, fertige
   Fremdgewichte) auf `ball_val1`; das beste ins Produkt. Danach neue Labels aus ungenutzten Spielen
   mit den besten Netzen als Hilfe, Training mit allen Daten inklusive DeepSport. Leitfrage: Was
   bringen 10 Punkte Ball an Würfen, Toren und Ballbesitz?
4. **Wer ist wer (Integration):** Wiedererkennung (FastReID) und Rollen-Klassifikator messen und
   einschalten, wenn sie helfen (heute ein Viertel benannt, 22 von 72 Schiedsrichtern und
   Bankpersonen als Spieler geführt).
5. **Praxistest (Lukas):** zwei bis drei eigene Spiele aus verschiedenen Hallen auf Staging, von
   Upload bis Prüfen; Notizen mit Videozeit und Screenshots.

Nicht in Phase A: zweistufige Analyse (Würfe zuerst, Nummern danach). Sie ist eine reine
CPU-Übergangslösung (etwa 3 Tage) und kommt nur, wenn bis 7.12. kein GPU-Kontingent da ist.

## Phase B: Azure-GPU (sobald das Kontingent ≥ 1 ist)

- Deploy `gpu = on` nach `docs/runbooks/gpu-kontingent.md` Abschnitt 3; tägliche Prüfung um 08:00.
- Kriterium 1 mit Reserve; Rückennummern wieder an, wenn sie dort nicht mehr bremsen.
- Ballnetz auf jedem Bild statt auf jedem dritten: dichterer Ballpfad für Ballbesitz und Wurfort.
- Fallback am 7.12. ohne Kontingent: zweistufige Analyse umsetzen (Plan der Audit-Sitzung).

## Phase C: Prüfpunkt (um den 14.12.)

- Die vier Kriterien auf Dev messen, nicht auf dem Endtest; dazu Lukas' Praxistest.
- Entscheid:
  - Kriterien 2 und 4 erreicht: weiter Richtung automatische Statistik.
  - Nicht erreicht: das Produkt als Schnitt-Werkzeug mit Bestätigen positionieren. Würfe und Tore
    werden gefunden, der Trainer bestätigt.
- Danach erst: Lizenzen klären oder ersetzen (Register `infra/model-licences.json`).

## Danach, wenn es trägt

- Teure Modelle nur in Angriffs- und Abschlussphasen statt über das ganze Video.
- Wurfbild pro Spieler und Torhüter-Quote aus bestätigten Würfen.
- Antworten der Trainer aus «Prüfen» als laufende Labels für den Klassifikator.
