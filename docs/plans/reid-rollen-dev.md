# ReID und Rollen-Klassifikator auf Dev (Auftrag 30.11.2026)

Lukas, 30.11.: Lizenzen zählen bis auf Weiteres nicht, nur ob das Produkt nutzbar wird. Zwei Modelle
sind heute nur aus Lizenzgründen aus: ReID (FastReID BoT-R50, `models/reid/reid-6f3e1b1d0534.onnx`)
und der Rollen-Klassifikator (`roles.onnx`, ml/roles). Diese Seite hält die Regel fest, **bevor**
gemessen wird; die Ergebnisse folgen darunter, die Regel wird nachher nicht verändert.

## Messung
- Daten: nur Dev, die zwei Testclips SG Horgen H1 und H2 (je 5 min) mit den eingefrorenen Labels
  `ml/gold/data/identity_dev_v1.json` (Wer ist wer) und `sides_dev_v1.json` (Seiten). Nie der Endtest.
- Beobachtungen: ein Produkt-Lauf `observe` pro Clip mit ReID (`reid_every` 30) und Rollen
  (`role_every` 30), Einstellungen sonst wie die CPU-App. Die Varianten entstehen aus denselben
  Beobachtungen, indem die Auswertung Einbettungen und Rollen weglässt:
  `basis` (beides weg, heutiges Produkt), `+reid`, `+rollen`, `+beides`.
- Rollen-Modell: Es liegt nirgends mehr (weder Bucket noch Kaggle). Es wird nach `ml/roles` neu
  trainiert (gleiche Daten und Schritte) und ohne Änderung der Pipeline als ONNX exportiert.
- Kennzahlen je Variante:
  - `ml/eval/identity_dev.py` mit und ohne `--roster`: richtig, falsch, unbenannt, benannter Anteil;
    neu dazu `ref_as_player` (Label R: Schiedsrichter, Staff, Bank, auf einer Spieler-Spur) und
    `gk_right` (Label G auf einer Torhüter-Spur);
  - `ml/eval/track_purity.py` je Clip: gemischte Spuren;
  - `ml/eval/sides_dev.py`: Anteil richtige / falsche / keine Seite und Zahl der Ereignisse
    (Kandidaten).
- Laufzeit: zusätzliche CPU-Sekunden pro Videosekunde für ReID und Rollen aus den Stufenzeiten.

## Regel (vor der Messung festgelegt)
Ein Modell gilt als **messbar hilfreich**, wenn gegenüber `basis` in beiden Fällen (mit und ohne
`--roster`) gilt:
- ReID: richtig mindestens +2, falsch höchstens +1, benannter Anteil nicht tiefer.
- Rollen: `ref_as_player` mindestens 3 weniger, `gk_right` nicht tiefer, richtig höchstens 1 tiefer,
  falsch höchstens +1.
- Für beide: gemischte Spuren je Clip höchstens +1; Seiten: Anteil richtig höchstens 2 Punkte tiefer,
  Zahl der Ereignisse höchstens ±10 %.

Was hilft, kommt auf Staging, mit Register-Eintrag `test-only` und Eintrag in `test_only_in_infra`;
der Lizenz-Test bleibt unverändert. Kostet es auf der CPU so viel, dass ein 60-min-Spiel über 5 h
Analyse käme (heute 2,46 x Videolänge gemessen, #140), läuft es nur im GPU-Job; die Kosten werden
in jedem Fall beziffert.

### Nachtrag vor den Ergebnissen (30.11., Entscheide des Chefs)
- ReID kostet auf der CPU 3,4 bis 4,9 Sekunden pro Videosekunde (gemessen im ersten Lauf, 2 Kerne):
  auf der CPU ausgeschlossen. Hilft es nach der Regel oben, läuft es nur mit GPU.
- Rollen kosten 0,06 bis 0,09 s pro Videosekunde: hilft es nach der Regel, kommt es überall.
- Zusätzlich Rollen **ohne Rückennummern** (künftiger CPU-Standard), Schalter `--no-numbers` in
  `identity_dev.py` und `sides_dev.py`, `LEVERS=no_numbers` in `track_purity.py`. Regel dort:
  `ref_as_player` mindestens 3 weniger, `gk_right` nicht tiefer, Seiten und Ereignisse wie oben.
- Die Beobachtungen stammen aus Läufen direkt auf den Clips. Weil die Detektionen eines neuen Laufs
  nicht in derselben Reihenfolge stehen wie im Label-Lauf, sucht `identity_dev.py --match-box` die
  Person über die Box (Überlappung mindestens 0,5); alle Varianten nutzen dieselben Beobachtungen.

## Ergebnisse (30.11.2026)

**Beobachtungen:** je ein Produkt-Lauf direkt auf den Clips (ohne erneute Umwandlung), ReID und
Rollen an, 2 Kerne. Beide Clips kalibrieren; alle 186 Labels treffen ihre Detektion (Index und Box
gleich, 94/94 und 92/92). Ein erster Lauf über die Produkt-Umwandlung traf die Label-Indizes nur
zum Teil und H1 kalibrierte nicht; er ist verworfen.

**Rollen-Modell:** neu trainiert nach `ml/roles` (Roboflow, 1 500 Schritte). Auf den zurückgehaltenen
Hallen Recall Spieler / Torhüter / Schiedsrichter 91 / 77 / 72 %, Precision 94 / 72 / 62 % (das
README nannte 97 / 67 / 69 % Recall). Der Produkt-`RoleClassifier` liest den Export
(`roles.onnx`, sha256 f06c6ee98ad3…) und trifft 90 % von 600 zurückgehaltenen Ausschnitten.

**Laufzeit** (Stufenzeiten, 300 s Video, 2 Kerne):

| Stufe | H1 | H2 | pro Videosekunde |
|---|---|---|---|
| ReID (`appearance_net`) | 1 028 s | 1 475 s | 3,4 bis 4,9 s |
| Rollen | 20 s | 25 s | 0,07 bis 0,08 s |

**Wer ist wer** (`identity_dev.py`, 27 sichtbare Nummern, 31 Proben R, 17 Proben G):

| Variante | benannt | richtig | falsch | unbenannt | R auf Spieler-Spur | G richtig |
|---|---|---|---|---|---|---|
| basis | 18,8 % | 8 | 1 | 18 | 5 | 11 |
| + ReID | 26,1 % | 8 | 2 | 17 | 5 | 11 |
| + Rollen | 18,8 % | 8 | 1 | 18 | **11** | 11 |
| + beides | 26,1 % | 8 | 2 | 17 | 11 | 11 |
| basis, Kader | 21,7 % | 10 | 0 | 17 | 5 | 11 |
| + ReID, Kader | 28,3 % | 10 | 2 | 15 | 5 | 11 |
| + Rollen, Kader | 21,7 % | 10 | 0 | 17 | 11 | 11 |
| + beides, Kader | 28,3 % | 10 | 2 | 15 | 11 | 11 |
| ohne Nummern | 0 % | 0 | 0 | 27 | 5 | 11 |
| ohne Nummern + Rollen | 0 % | 0 | 0 | 27 | **11** | 11 |

**Seiten** (`sides_dev.py`): in allen Varianten 100 % richtige Seite auf beiden Clips, mit und ohne
Torhüter-Labels. Ereignisse H1 9 / 9, H2 12 / 13; mit Rollen H2 11 / 12 (−1, innerhalb ±10 %).

**Teamreinheit** (`track_purity.py`): gemischte Spuren H1 0, H2 0 in allen Varianten mit Nummern;
ohne Nummern H1 1 (mit und ohne Rollen). Keine Änderung durch ReID oder Rollen.

### Entscheid nach der Regel
- **ReID: nicht hilfreich.** Richtig bleibt gleich (8 / 10), falsch steigt um 1 bis 2. Die benannte
  Zeit steigt um 7 Punkte, aber mit mehr Fehlern. Es kommt auch nicht in den GPU-Job.
- **Rollen: nicht hilfreich, schlechter.** Schiedsrichter, Staff und Bank auf Spieler-Spuren steigen
  von 5 auf 11 von 31, mit und ohne Nummern; Torhüter unverändert.
  - Ursache (nachgeprüft): 7 der 31 R-Proben ändern sich, alle von «referee» weg; 6 werden «away»,
    1 «home_gk». Die Regel «nach der Farbe Schiedsrichter, für das Netz klar keiner: zurück zu einem
    Team» (`roles.apply_roles`, `not_referee_p` 0,15) holt Bankpersonen und Staff in Zivil auf das
    Team zurück. Das Netz kennt nur Spieler, Torhüter und Schiedsrichter, keine Bank.
- **Darum kommt keines der beiden Modelle auf Staging**; Register und Infra bleiben unverändert.

### Vorschlag (neuer Hebel, braucht eine eigene Regel vor der Messung)
Rollen nur für die ersten beiden Regeln nutzen (Schiedsrichter und Torhüter finden, die die Farbe
nicht fand) und die dritte Regel (Farb-Schiedsrichter zurück zu einem Team) weglassen oder auf
Spuren beschränken, die im Feld stehen. Auf diesen Labels würde das die 6 falschen Rückholungen
vermeiden; ob dann noch ein Gewinn bleibt, ist offen (heute findet die Farbe schon 26 von 31).

Die Zahlen sind nicht direkt mit «22 von 72» aus dem Audit vergleichbar: Dort zählten auch die
Nicht-Feldspieler-Labels eines anderen Laufs; hier gelten die 31 R-Proben der eingefrorenen Labels.

## Neuer Hebel: Rollen ohne Rückholung (Regel vor der Messung, 30.11.)
Freigabe des Chefs nach dem Ergebnis oben. Ein Versuch; ist er nicht klar besser, wird er beendet.

- **Hebel:** Der Rollen-Klassifikator findet nur noch Schiedsrichter und Torhüter, die die Farbe
  nicht fand (Regeln 1 und 2 in `roles.apply_roles`). Die Regel 3 «nach der Farbe Schiedsrichter,
  für das Netz klar keiner: zurück zu einem Team» entfällt (Schalter in `roles.py`, Standard bleibt
  bis zum Entscheid wie heute).
- **Messung ohne Rückennummern** (CPU-Standard nach #205), Vergleich mit `basis` ohne Nummern; dazu
  zur Einordnung auch mit Nummern:
  - Wer ist wer (`identity_dev.py`, 5-min-Clips): `ref_as_player`, `gk_right`;
  - Seiten und Ereignisse (`sides_dev.py`), Teamreinheit (`track_purity.py`);
  - **Ballbesitz** auf den 10-min-Clips Horgen H1/H2 gegen die eingefrorenen Labels
    (`ml/integration/possession/labels/truth.json`), Methode «Position» (`poss_methods`, heutiges
    Produkt) auf den Spuren des Produkt-Trackings dieser Beobachtungen: Sekunden richtig, Präzision,
    Team vergeben in Sekunden ohne Besitz.
- **Klar besser**, wenn ohne Nummern alles gilt:
  - `ref_as_player` mindestens 2 tiefer als `basis` (heute 5 von 31), `gk_right` nicht tiefer;
  - Ballbesitz: Sekunden richtig nicht tiefer als `basis` minus 1 Pp, Präzision nicht tiefer als
    `basis` minus 1 Pp, Team in Sekunden ohne Besitz nicht höher als `basis` plus 2 Pp;
  - Seiten: Anteil richtig höchstens 2 Punkte tiefer, Ereignisse ±10 %; gemischte Spuren je Clip
    höchstens +1.
- Ist der Hebel klar besser, kommt er überall (Kosten 0,07 bis 0,08 s pro Videosekunde): Rollen-Modell
  mit Register-Eintrag `test-only` und Eintrag in `test_only_in_infra`, Regel 3 aus.

### Ergebnis «Rollen ohne Rückholung» (30.11.)
Beobachtungen: wie oben für die 5-min-Clips; für den Ballbesitz je ein Produkt-Lauf auf den
10-min-Clips Horgen H1/H2 (Rollen an, ReID aus, 311 bzw. 286 Spuren; Rollen 48 bzw. 58 s für 609 s).

| Ohne Nummern | R auf Spieler-Spur | G richtig | Seiten | gemischte Spuren H1 / H2 | Ballbesitz richtig | Präzision | Team ohne Besitz |
|---|---|---|---|---|---|---|---|
| basis | 5 von 31 | 11 von 17 | 100 % | 1 / 0 | 77,71 % | 95,27 % | 75,54 % |
| + Rollen (heutige Regeln) | 11 | 11 | 100 % | 1 / 0 | 77,71 % | 95,27 % | 75,54 % |
| + Rollen ohne Regel 3 | 5 | 11 | 100 % | 1 / 0 | 77,71 % | 95,27 % | 75,54 % |

Mit Nummern gleich: ohne Regel 3 richtig / falsch 8 / 1 (Kader 10 / 0), R auf Spieler-Spur 5, wie
`basis`. Ballbesitz mit Nummern ebenfalls 77,71 / 95,27 / 75,54 %.

**Entscheid: nicht klar besser, beendet.** Ohne Regel 3 ist der Klassifikator auf diesen Labels
wirkungslos: Die Regeln 1 und 2 finden keinen Schiedsrichter und keinen Torhüter, den die Farbe
nicht schon fand. Der Ballbesitz (Methode «Position») ändert sich in keiner Variante, auch nicht mit
der Rückholung; die von der Farbe als Spieler geführten Schiedsrichter verschieben hier keine
Besitz-Sekunde. Der Schalter `roles.RECLAIM_COLOUR_REFEREES` bleibt auf dem heutigen Wert, das
Rollen-Modell bleibt aus, Register und Infra unverändert.
