# Wurf-Clip-Klassifikator als zweite Stufe (Pilot, ab 30.11.2026)

Ziel (Prüfpunkt um den 14.12., docs/OPEN_QUESTIONS.md): mindestens 85 % der Würfe gefunden und
mindestens 50 % der Wurf-Vorschläge echt. Heute (Dev, `stand-2026-11-26.md`): 74.5 % der Würfe mit
Kandidat in ±2 s, 100 % im Fenster, Präzision in ±2 s 20.4 %. Die Kandidaten
(`goalcandidates.py`) sehen nur Kameraschwenk und Spielerbewegung, nie die Bildpixel. Ein
Klassifikator auf einem kurzen Clip pro Kandidat soll die Fehlalarme senken, ohne Würfe zu verlieren.

Diese Regel ist **vor jeder Messung** committet.

## Daten und Hallenregel

Tabu für Training, Schwellenwahl und jede Auswahl:
- die 42 Endtest-Spiele (`ml/gold/shot_endtest_segments.json`, `ml/gold/data/shot_endtest_*`)
  und alle Spiele ihrer Heimteams (inkl. RTV Basel, Kadetten, Nati);
- die Spiele von Ball-Testset 2 (`ml/ball/test_games.json`) und alle Spiele ihrer Heimteams.

Heimteam wie in `ml/ball/testset_pick.home_team`.

**Erlaubt (Entscheid der Hauptsitzung vom 30.11., Variante B):** die Hallen von Ball-Testset 1
(Horgen, Leimental, Uznach, Eisenach, Wetzlar, Cottbus). Begründung: Der Klassifikator berührt
weder das Ballnetz noch die Ball-Messung; seine Ausgabe fliesst nie in `eval_ball*`. Die
Ball-Testsets bleiben damit für das Ballnetz unverbraucht. Ohne diese Ausnahme blieben von 47
Spielen mit Spielbericht und Uhr nur 4 übrig (etwa 60 Wurf-Ereignisse).

Erlaubt sind damit 40 Spiele mit Spielbericht und gelesener Uhr, darunter 12 der 13 Dev-Spiele
(RTVBasel–Kadetten ist Endtest-Heimteam und fällt weg).

## Labels

- **Spielberichte:** Tor, 7m-Tor, Wurf Parade, 7m Parade, Wurf Fehler, 7m Fehler, Empty Goal
  (`segment_clock.game_labels`, Zeit über die gelesene Matchuhr). Geblockte Würfe fehlen in den
  Berichten. Abwurf ≈ Berichtzeit minus 4 s (Median der Dev-Marken).
- **Dev-LLM-Marken** `ml/gold/data/shot_release_dev_llm.json` (Abwurfzeit); wo vorhanden, ersetzen
  sie die Berichtzeit.
- **Kandidat positiv**, wenn ein Wurf (Bericht oder Marke) mit geschätzter Wurfzeit (`goal_ms`) in
  ±2 s liegt. **Negativ**, wenn mehr als 6 s von jedem Bericht-Ereignis (auch Fehler,
  Zeitstrafen usw.) und jeder Marke entfernt. Dazwischen nicht im Training.

## Modell (Pilot)

- Kandidaten: `goalcandidates.from_observations` auf den gespeicherten Beobachtungen, Wurf-Kandidaten
  bis Rate 4, ohne Uhr (`play=None`), wie in `stand-2026-11-26.md`.
- Clip: geschätzte Wurfzeit −4 bis +2 s, 4 Bilder pro Sekunde.
- Merkmale: eingefrorenes, vortrainiertes 2D-CNN (MobileNetV3 bzw. EfficientNet-B0, torchvision)
  pro Bild; zeitliches Pooling; kleiner Kopf (logistische Regression bzw. 1D-Conv). Erst wenn das
  nicht trägt: X3D-S feinabgestimmt (Lizenzen zurückgestellt, Entscheid 30.11.).

## Validierung

- Leave-one-game-out über die 12 erlaubten Dev-Spiele (49 Segmente minus RTVBasel–Kadetten).
- Pro Falte: Training auf allen erlaubten Bibliotheksspielen und den übrigen Dev-Spielen, **ohne**
  Spiele desselben Heimteams wie das Testspiel.
- **Schwelle pro Falte nur aus den Trainingsdaten:** die höchste Schwelle, bei der dort 97 % der
  positiven Kandidaten bleiben (Trainings-Scores per innerer Kreuzvalidierung, nicht auf den
  eigenen Trainingsbeispielen).
- Wahrheit für die Messung: die Dev-LLM-Marken (94 sichere Würfe; Recall gegen sichere Marken,
  Präzision gegen alle Marken), Zuordnung wie `shot_segments_eval._match` (nächster zuerst, jeder
  Kandidat einmal).
- 95-%-Intervalle: Bootstrap über Spiele (2000 Ziehungen).

## Entscheidregel

Gemessen gepoolt über die LOGO-Falten, mit gegen ohne zweite Stufe auf denselben Kandidaten:

**GO**, wenn alle drei gelten:
1. Recall im Fenster (Peak −3/+8 s um den Abwurf) mindestens 95 % (heute 100 %);
2. Präzision in ±2 s mindestens 40 % (heute 20.4 %);
3. untere 95-%-Grenze des Präzisionsgewinns in ±2 s (Bootstrap über Spiele) grösser als
   +10 Punkte.

Sonst **NO-GO** mit Bericht.

Zusätzlich berichtet, nicht entscheidend:
- Präzision im Fenster −3/+8 s (der Prüfpunkt verlangt dort mindestens 50 %);
- Recall in ±2 s;
- Kandidaten pro Minute;
- Tor / gehalten / daneben.

Der Endtest wird in diesem Pilot nicht gelesen.

## Rechnen

- **Kandidaten** werden hier auf CPU aus den gespeicherten Beobachtungen gerechnet: Dev-Kernels
  `handball-shot-dev-0..4`, Warteschlange `handball-obs-q*`.
- **Clips und Merkmale:** ein T4-Kernel (etwa 2 bis 3 h), höchstens ein eigener GPU-Kernel
  gleichzeitig. Die CPU-Slots der Warteschlange bleiben unberührt.
- **Kopf:** Das Training läuft hier auf CPU.
- **Produkt:** Laufzeit auf 2 vCPU wird im Pilot gemessen.
