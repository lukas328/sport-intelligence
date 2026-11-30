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
