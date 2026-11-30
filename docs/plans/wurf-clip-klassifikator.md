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

## Ergebnis Pilot 1 (30.11.2026): NO-GO

Kernel `handball-shot-clips-0` (T4, 25 min: 19 min Clips schneiden, 4.5 min Merkmale), 1415
Kandidaten aus 124 Segmenten von 37 erlaubten Spielen. Davon beschriftet: 277 positiv, 794 negativ.
Auswertung: `ml/integration/shot_clip/evaluate.py`; Zahlen in
`ml/integration/results/shot_clip_pilot_{mnv3,effb0}.json`.

Gemessen auf den 12 erlaubten Dev-Spielen (84 sichere Würfe, 138 min), LOGO ohne Heimteam des
Testspiels. Die Klammern sind 95-%-Intervalle (Bootstrap über Spiele).

| Messung | ohne 2. Stufe | MobileNetV3 | EfficientNet-B0 |
|---|---|---|---|
| Recall ±2 s | 77.4 % (65.7 bis 89.3) | 76.2 % (63.4 bis 89.2) | 63.1 % (48.4 bis 76.8) |
| **Recall im Fenster −3/+8 s** (Regel: ≥ 95 %) | 96.4 % (92.9 bis 100) | 95.2 % (91.5 bis 98.8) | 81.0 % (64.9 bis 92.5) |
| **Präzision ±2 s** (Regel: ≥ 40 %) | 19.9 % (15.7 bis 24.6) | 21.3 % (16.2 bis 26.5) | 26.0 % (19.9 bis 33.5) |
| Präzision im Fenster −3/+8 s (Prüfpunkt: ≥ 50 %) | 25.0 % (21.0 bis 29.3) | 26.8 % (21.8 bis 32.0) | 32.8 % (27.1 bis 39.5) |
| **Präzisionsgewinn ±2 s** (Regel: Untergrenze > +10 Punkte) | | +1.4 (+0.2 bis +3.0) | +6.1 (+1.7 bis +10.7) |
| Kandidaten pro Minute | 3.86 | 3.57 | 2.43 |

Beide verfehlen die Regel klar.
- **MobileNetV3:** hält den Recall, wirft aber fast nichts weg.
- **EfficientNet-B0:** wirft mehr weg und verliert dabei 15 Punkte Recall im Fenster.

Die Schwelle liegt in fast allen Falten nahe 0. Grund: 97 % der positiven Trainingskandidaten
behalten heisst, auch die schwächsten Scores durchzulassen.

**Diagnose (nach der Messung, nicht Teil der Regel)** (`auc_diag.py`, LOGO-AUC auf den 424
beschrifteten Dev-Kandidaten):

| Merkmale | AUC, Heimteam draussen | AUC, gleiches Heimteam erlaubt |
|---|---|---|
| MobileNetV3, global | 0.79 | 0.85 |
| EfficientNet-B0, global | 0.76 | 0.87 |
| MobileNetV3, 3 x 5 Raster | 0.78 | 0.87 |
| zum Vergleich: Score des Kandidaten selbst | 0.94 | |

Lesart:
- **Die Bilder tragen Signal**, aber eingefrorene ImageNet-Merkmale mit linearem Kopf reichen bei
  einer neuen Halle nicht für «97 % behalten und die Hälfte wegwerfen».
- **Die Halle zählt:** Mit Spielen desselben Heimteams im Training steigt die AUC um 6 bis 11 Punkte.
- **Wenig Training pro Falte:** Für die 8 Horgen-Falten bleiben nur 318 Trainingskandidaten, weil
  alle Horgen-Spiele draussen sind.
- **Die beschrifteten Negativen sind leicht:** Sie liegen mehr als 6 s von jedem Ereignis weg. Die
  schweren Fehlalarme 2 bis 6 s neben einem Ereignis sind unbeschriftet, darum sagt der hohe
  Kandidaten-Score-AUC wenig über die Präzision.

Mögliche nächste Schritte (je mit neuer Regel vor der Messung):
1. **X3D-S** (oder ein anderes Videomodell) feinabgestimmt, statt eingefrorener Bildmerkmale.
2. **Bewegungsfokus:** Ausschnitt um Tor und Spielerballung statt Vollbild 512 px. Ein Wurf ist
   ein kleiner Teil des Bildes.
3. **Mehr Labels aus den 56 erlaubten Warteschlangen-Spielen ohne Bericht:** LLM-Durchgänge über
   die Kandidaten-Clips, die als JPEG in der Kernel-Ausgabe liegen. Damit auch die schweren
   Negativen nahe an Ereignissen.

Die Laufzeit im Produkt ist nicht gemessen, weil kein Einbau folgt.

## Versuch 2: X3D-S feinabgestimmt, Ausschnitt, Bewegungsmerkmale (Regel vor der Messung)

Entscheid der Hauptsitzung vom 30.11.: ein letzter Versuch auf diesem Weg. Ist auch er NO-GO,
wird abgeschlossen; dann steht hier, was es bräuchte (Labelmenge, Ausschnitt).

Gleich wie Pilot 1:
- dieselben 1415 Kandidaten, dieselben Labels und dieselbe Hallenregel (Variante B);
- dieselbe Validierung: LOGO über die 12 erlaubten Dev-Spiele, ohne Heimteam des Testspiels;
- dieselbe Wahrheit (Dev-LLM-Marken) und dieselben Metriken mit Bootstrap über Spiele;
- **dieselbe Entscheidregel:**
  1. Recall im Fenster −3/+8 s mindestens 95 %;
  2. Präzision ±2 s mindestens 40 %;
  3. untere 95-%-Grenze des Präzisionsgewinns grösser als +10 Punkte.
- Präzision im Fenster −3/+8 s wird berichtet.

Neu, fest vor der Messung:
- **Eingabe:** 13 Bilder mit 2 pro Sekunde von −4 bis +2 s um die geschätzte Wurfzeit. Quelle
  sind die JPEG-Clips der Kernel-Ausgabe `handball-shot-clips-0`.
- **Ausschnitt:** Quadrat über die volle Bildhöhe (bei 16:9 etwa 56 % der Breite), zentriert auf
  den Median der Personen-Mitten von −1.5 bis +0.5 s um die geschätzte Wurfzeit
  (`shot_clip/crops.py`). Im Angriff liegt die Spielerballung um den Torraum. Ohne Personen:
  Bildmitte. Skaliert auf 182 x 182 px.
- **Modell:** X3D-S, vortrainiert auf Kinetics-400 (pytorchvideo). Falls es auf Kaggle nicht
  ladbar ist: torchvision S3D (Kinetics-400). Feinabgestimmt werden die letzten zwei Stufen und
  der Kopf.
- **Kopf:** linear auf [gepoolte Videomerkmale, Kandidaten-Score (standardisiert), Rate 2 ja/nein]
  (Wurf-Kandidaten haben Rate 2 oder 4).
- **Training, fest:**
  - AdamW, Lernrate 1e-4 für den Rumpf und 1e-3 für den Kopf, 8 Epochen, Batch 16;
  - BCE mit Klassengewicht (positiv : negativ);
  - Augmentierung: horizontal spiegeln, Ausschnitt um bis zu ±10 % der Breite verschieben;
  - Seed 0, keine Abstimmung von Hyperparametern.
- **Schwelle:** wie Pilot 1 (97 % der positiven Trainingskandidaten bleiben), aber mit 3 statt 5
  inneren Falten, gruppiert nach Spiel (Rechenzeit).
- **Rechnen:** ein T4-Kernel (`handball-shot-x3d-0`), 12 äussere x (1 + 3 innere) Trainings.
  Ausgabe: Wahrscheinlichkeit pro Testkandidat und Schwelle pro Falte; die Metriken rechnet
  `evaluate.py --preds` hier.

## Ergebnis Versuch 2 (30.11.2026): NO-GO, Abschluss

Kernel `handball-shot-x3d-0`: X3D-S geladen (kein Rückfall auf S3D), 12 äussere Falten,
93 min T4. Metriken mit `evaluate.py --preds`, Bootstrap über die 12 Dev-Spiele (2000 Ziehungen).
Ergebnisdatei: `ml/integration/results/shot_clip_x3d.json`.

| Mass (84 sichere Würfe, 138 min) | Basis | X3D-S + Score | 95-%-Intervall X3D |
|---|---|---|---|
| Recall ±2 s | 77.4 % | 76.2 % | 62.5 bis 89.2 % |
| Recall Fenster −3/+8 s | 96.4 % | **94.0 %** | 88.9 bis 98.8 % |
| Präzision ±2 s | 19.9 % | **29.4 %** | 23.8 bis 35.8 % |
| Präzision Fenster −3/+8 s | 25.0 % | 36.7 % | 30.6 bis 43.1 % |
| Kandidaten pro Minute | 3.86 | 2.59 | |
| Gewinn Präzision ±2 s | | +9.5 Punkte | **+6.8 bis +12.5** |

Entscheid nach der vorab committeten Regel: alle drei Bedingungen verfehlt (Recall im Fenster
unter 95 %, Präzision unter 40 %, untere Grenze des Gewinns unter +10 Punkte). **NO-GO.**
Gegenüber Pilot 1 (MobileNetV3 +1.4, EfficientNet-B0 +6.1 Punkte) ist das der beste Bildansatz,
aber weit weg vom Ziel.

### Diagnose (nach der Messung, nicht Teil der Regel)

- AUC auf den 424 beschrifteten Dev-Kandidaten: X3D-Kopf 0.936, Kandidaten-Score allein 0.938.
  Horgen-Spiele 0.933, übrige 0.942. Der Kopf lernt im Wesentlichen den Score nach; die
  Videomerkmale tragen nichts Messbares bei.
- **Kontrolle: Score-Schwelle allein** (gleiche 97-%-Regel auf den positiven Trainingskandidaten
  der anderen Heimteams, Schwelle 1.63 bis 1.73):

  | Mass | Basis | Score-Schwelle | 95-%-Intervall |
  |---|---|---|---|
  | Recall ±2 s | 77.4 % | 77.4 % | 65.7 bis 89.3 % |
  | Recall Fenster | 96.4 % | 92.9 % | 87.9 bis 97.6 % |
  | Präzision ±2 s | 19.9 % | 34.1 % | 26.9 bis 41.6 % |
  | Präzision Fenster | 25.0 % | 40.8 % | 34.2 bis 47.8 % |
  | Gewinn Präzision ±2 s | | +14.2 Punkte | +11.0 bis +17.5 |

  Die reine Score-Schwelle ist besser als jedes Bildmodell. Sie ist aber auch kein GO: Recall
  im Fenster fällt unter 95 % und die Präzision bleibt unter 40 %. Da diese Zahl nachträglich
  gesehen ist, gilt sie nur als Hinweis; eine Score-Schwelle in `goalcandidates.py` bräuchte eine
  eigene, vorab committete Regel auf frischen Dev-Daten.

### Was es bräuchte

- **Labelmenge:** Im Moment 277 positive und 794 negative Kandidaten aus 40 Spielen, davon nur
  84 sichere Würfe im Dev. Die Horgen-Falten trainieren auf 318 Kandidaten. Für einen Bildklassifikator,
  der über den Score hinaus etwas lernt, schätze ich mindestens 1500 bis 2000 sauber beschriftete
  Würfe aus 25 oder mehr Hallen. Die Spielberichte reichen dafür nicht: geblockte Würfe fehlen,
  und die Zeit ist nur auf ±1 s genau (Wurf etwa 3.9 s vor der Berichtzeit, Quartile 3.2 bis 4.7 s).
- **Ausschnitt:** Der Personen-Median trifft die Spielerballung, das Tor aber nicht immer. Nötig
  wäre ein Ausschnitt, der Werfer und Tor gemeinsam enthält (Torposition aus der Hallenvorlage,
  Werfer aus dem Ball- oder Posen-Tracking) und höher aufgelöst ist (mindestens 320 px statt 182 px),
  damit Ballflug und Torhüter sichtbar sind.
- **Zeit:** Die Bewegungsspitze liegt bis zu 2 s neben dem Abwurf. Ein Clip-Modell müsste den
  Abwurf selbst finden (zeitliche Lokalisierung statt Ja/Nein auf festem Fenster).

### Wie es weitergeht

Kein weiterer Bildversuch für den Checkpoint am 14.12. Der Hebel für die Präzision kommt aus
den Prüfen-Antworten der Trainer: Jede bestätigte oder verworfene Wurfmarke ist ein sauberes
Label aus der richtigen Halle. Sobald einige hundert davon vorliegen, lohnt sich zuerst eine
vorab committete Score-Schwelle in `goalcandidates.py` und erst danach wieder ein Bildmodell.
