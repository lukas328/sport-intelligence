# Ballnetz ohne DeepSport: Plan über hr1 hinaus

Stand 26.11.2026, Analyse-Sitzung. **Plan, keine Umsetzung vor dem OK der Hauptsitzung.**

## Ausgangslage

- hr-nods: Ballnetz ohne nicht-kommerzielle Daten, im Produkt erlaubt (`infra/model-licences.json`).
  Auf Ball-Test 2 (eingefrorene LLM-Labels, 85 Bälle, 42 neue Hallen) findet es 68,2 % als
  Top-1 im 12-px-Radius (CI 57,1 bis 79,8). hr1 kommt auf 72,9 % (CI 64,0 bis 82,1), ist aber mit
  DeepSport (CC BY-NC-SA) trainiert, also nur Test.
- Paarweise trifft nur hr1 9 Bälle und nur hr-nods 5. Bei 85 Bällen ist ein Unterschied unter etwa
  10 Punkten nicht auflösbar (`ml/ball/LINEAGE.md` §3). Ein «über hr1» ist mit dem heutigen Test
  darum gar nicht messbar.
- Nicht erlaubt: DeepSport, EIGD, SportsMOT, WASB-Gewichte, DINOv3 und jede Destillation aus hr1
  oder hrp1. Dazu gehört auch, Kandidaten dieser Netze als Label-Hilfe zu zeigen (siehe Schritt 2).
- Was heute im Training steckt:
  - Batch von 252 Kacheln (`train_hr_nods_push.py`).
  - Die besten Labels bekommen nur 12 Positive pro Batch (5 %): menschlich bestätigte LLM-Punkte
    D13 (5767 Punkte, 150 Clips, 57 Spiele) und die Peaks des Owners D11.
  - Die OWLv2-Pseudo-Labels (ungeprüft) bekommen 36, die selbst geminten Tracklets 24.
  - hr-nods hat den DeepSport-Anteil der kleinen Gruppe D2 bis D4 gegeben (130 Owner-Frames,
    Pfade, Zufallsnegative), nicht den menschlichen Labels.
- Die Trainings-Clips decken nur 57 der 226 Spiele der Bibliothek ab.
- Beide hr-Netze lernten am Budget-Ende noch. Weiter trainieren mit halber Lernrate brachte aber
  nichts (hr2, hrp2).
- Fehlerbilder (ältere Netze): 41 % der falschen Peaks liegen auf Händen. 45 % der echten Bälle
  liegen innerhalb von 15 px eines Handgelenks. Für hr-nods fehlt eine Fehleranalyse nach
  Kategorien.

## Schritte

Reihenfolge nach Nutzen pro Aufwand. Jeder Schritt hat eine vorab festgelegte Entscheidregel. Gemessen
wird nur auf dem erweiterten Ball-Test (Schritt 0), nie auf dem Wurf-Endtest.

### 0. Messbar machen (Voraussetzung)

- **Was:** Ball-Test 2 von 85 auf etwa 250 Bälle erweitern.
  - Neue Frames aus denselben 42 Testspielen, ausserhalb der bestehenden Test-Frames, von Gold v1
    und vom Wurf-Endtest.
  - Zwei unabhängige LLM-Durchgänge ohne Detektor-Ringe, dritter Blick bei Uneinigkeit, eingefroren.
  - Dazu pro Ball eine Kategorie: in der Hand, Bewegungsunschärfe, klein oder fern, verdeckt, frei.
  - Danach eine Fehleranalyse hr-nods gegen hr1 pro Kategorie, nur Messung.
- **Warum:** Bei 250 Bällen wird ein Unterschied von etwa 6 Punkten auflösbar. Die Kategorien sagen,
  welcher der folgenden Schritte zieht.
- **Aufwand:** etwa ein Tag LLM-Labeling (rund 900 Frames, zwei Durchgänge), dann die Auswertung.
  GPU: keine (Netze auf CPU über 900 Frames).
- **Gewinn:** kein Punkt, aber erst damit ist jede weitere Aussage belastbar.

### 1. Batch-Mischung neu gewichten (billig)

- **Was:** Die menschlich bestätigten Labels (D13, D11, dazu die harten Negative D14) bekommen
  den Platz, den DeepSport hatte: etwa 40 statt 12 Positive pro Batch, aus OWLv2 und Tracklets
  entsprechend weniger. Sonst alles wie hr-nods (Code, Budget, Augmentierungen).
- **Ablation dazu:** derselbe Lauf ohne TeamTrack-Ball-Labels. Die Rechtslage der TeamTrack-Bälle
  ist offen (OPEN_QUESTIONS 4c). Ein Netz, das ohne sie gleich gut ist, macht die Frage
  gegenstandslos.
- **Aufwand:** zwei Kaggle-Läufe T4 je 9,5 h, gratis. Die Pipeline ist da, nur
  `train_hr_nods_push.py` wird angepasst.
- **Erwarteter Gewinn:** +2 bis +4 Punkte. Geschätzt, nicht belegt: die Labels mit dem besten
  Signal sind heute stark untergewichtet.
- **Regel:** weiter, wenn mindestens gleich gut wie hr-nods auf dem erweiterten Test.

**Regel für Schritt 1, festgelegt am 30.11. vor jeder Messung von hr-mix:**
- Messung nur auf dem Validierungs-Set `ml/gold/data/ball_val1_labels.json` (78 Bälle, 54 ohne
  Ball, sha256 03203dcd…) mit `ml/gold/eval_ball_test2.py --labels`. Kein Ball-Test 1 oder 2.
- Basis hr-nods: top-1 in 12 px 70,5 %, Fehlalarme bei 0,5 3,7 %.
- hr-mix ersetzt hr-nods als Ausgangspunkt, wenn alle drei Bedingungen gelten:
  - top-1 in 12 px mindestens 5 Punkte höher (≥ 75,5 %);
  - mehr Bälle, die nur hr-mix findet, als Bälle, die nur hr-nods findet;
  - Fehlalarme bei 0,5 höchstens 5 Punkte höher.
  Sonst bleibt hr-nods.
- Bei 78 Bällen wiegt ein Ball 1,3 Punkte. Die Regel ist darum nur eine Richtungsentscheidung für
  die nächsten Schritte, keine Freigabe fürs Produkt.

**Ergebnis Schritt 1 (30.11.): hr-mix ist nicht besser, hr-nods bleibt.**

| Netz | top-1 in 12 px | CI | gefunden bei 0,5 | Fehlalarme bei 0,5 / 0,3 |
|---|---|---|---|---|
| hr-nods | 70,5 % | 57,7–80,8 | 62,8 % | 3,7 % / 11,1 % |
| hr-mix | 67,9 % | 52,0–80,0 | 60,3 % | 3,7 % / 11,1 % |

Paarweise findet nur hr-mix 2 Bälle, nur hr-nods 4. Die menschlich bestätigten Labels stärker zu
gewichten, bringt also nichts Messbares. Zur Einordnung: hr1 (mit DeepSport) liegt auf derselben
Validierung ebenfalls bei 70,5 %. Ergebnis: `ml/integration/results/ballnet_step1_val.json`.

**Regel für die TeamTrack-Ablation, festgelegt vor der Messung:** Kernel `handball-ml-hr-nods-nott`
ist die hr-nods-Mischung ohne TeamTrack (deren Anteil geht an die eigenen Kacheln: our 60/30).
TeamTrack kann wegfallen, wenn die Ablation auf `ball_val1` höchstens 5 Punkte unter hr-nods liegt
(≥ 65,5 % top-1) und die Fehlalarme bei 0,5 höchstens 5 Punkte höher sind. Das ist ein Test auf
Nicht-Unterlegenheit, auflösbar bei 78 Bällen nur grob.

### 2. Mehr lizenzfreie Labels aus der Bibliothek (grösster Hebel)

- **Was:** 4000 bis 6000 neue LLM-Ballpunkte aus etwa 80 Spielen, die noch in keinem Training
  stecken.
  - Bestehende Pipeline in `ml/gold/`: Übersicht, Schlüsselbild-Durchgang, dichter Durchgang für
    schnelle Stellen. Der Pilot lag bei 98 % der sicheren Punkte innerhalb von 12 px.
  - Zwei Durchgänge. Ein Punkt zählt, wenn beide innerhalb von 30 px liegen.
  - Auswahl gezielt auf schwere Szenen: Würfe, Ball in der Hand, harte Pässe, hohe Bälle vor
    der Wand. Die Frames kommen aus der Kaggle-observe-Bibliothek (Segmente mit Bewegung und
    Personen).
- **Wichtig, Lizenz und Bias:**
  - Die observe-Ausgaben der Bibliothek enthalten Ballkandidaten von hrp1 (DeepSport). Diese
    Kandidaten werden NICHT als Ringe oder Vorschläge gezeigt, sonst ist es eine indirekte
    Destillation.
  - Ringe nur aus OWLv2 (Apache-2.0) oder hr-nods, oder gar keine. Ohne Ringe vermeidet man auch
    den bekannten Bias (in Gold wurden zu 66 bis 80 % Detektor-Kandidaten gewählt). Darum die
    Hälfte der Clips ohne Ringe.
- **Ausschlüsse:**
  - die 42 Ball-Testspiele und alle Spiele derselben Heimhalle;
  - die Hallen von Ball-Testset 1 (Horgen, Leimental, Uznach, Eisenach, Wetzlar, Cottbus);
  - die Wurf-Endtest-Spiele samt Hallen;
  - `ml/data/not_handball.json`.
  - Vereinsdaten nur nach Lukas' Entscheid zu Q-DATA-4.
- **Aufwand:** Labeling durch Subagenten. Eine Durchsatzzahl gibt es noch nicht. Der Pilot misst
  sie auf 2 Spielen, danach Hochrechnung und Freigabe. Grob geschätzt 3 bis 5 Tage, verteilt;
  das 5-h-Nutzungslimit begrenzt, es braucht Pausen. Eine Stichprobe (etwa 300 Punkte) prüft ein
  dritter Blick. GPU: ein Kaggle-Lauf, gratis.
- **Erwarteter Gewinn:** +4 bis +8 Punkte. Begründung: Der Stand der Technik nennt 3000 bis 5000
  geprüfte Frames aus 30 bis 50 Hallen als Grösse, ab der ein Ballnetz in neuen Hallen trägt
  (`ball-stand-der-technik.md`). Heute sind es 57 Spiele mit LLM-Punkten.
- **Regel:** ins Training, wenn die Doppel-Übereinstimmung auf dem Pilot mindestens 90 % innerhalb
  von 12 px beträgt. Sonst zuerst die Prompts verbessern.

### 3. Harte Beispiele gezielt

- **Was:**
  - Positive mit Ball in der Hand und unscharfem Ball. Konvention: Mitte der Unschärfe, wie bei
    BlurBall.
  - Harte Negative auf Händen, Köpfen und Bank-Objekten, aus den falschen Peaks von hr-nods selbst.
  - Verdeckungs-Augmentierung (Teile des Balls abdecken).
- **Aufwand:** klein, wenn Schritt 2 läuft (dieselbe Pipeline, andere Auswahl). Kein eigener
  GPU-Lauf, fliesst in den Lauf von Schritt 2.
- **Erwarteter Gewinn:** +1 bis +3 Punkte, vor allem weniger Fehlalarme auf Händen. Die
  Kategorien aus Schritt 0 sagen, ob es sich lohnt.

### 4. Ensemble aus zwei lizenzfreien Netzen

- **Was:** zwei BallHR-Netze aus zwei Folds über die Trainings-Clips, beide von Grund auf trainiert.
  Die Fold-Netze sind ohnehin geplant: sie liefern saubere Kandidaten für das Tracker-Rescoring.
  - Auf Gold v1 brachte hr1 + hrp1 73,8 % gegen 63,2 % und 65,7 % einzeln. Das ist der grösste
    gemessene Sprung in der ganzen Linie.
  - hrp (timm hrnet_w18, ImageNet-Start) ist nur zulässig, wenn die Lizenz der ImageNet-Gewichte
    geklärt ist (heute «ungeprüft»). Darum zuerst zwei Scratch-Netze.
- **Aufwand:** zwei Kaggle-Läufe, gratis.
- **Kosten im Produkt:** doppelte Ball-Inferenz auf CPU. Der Anteil des Ballnetzes an der
  Laufzeit ist hier nicht nachgemessen. Mit der Hauptsitzung zu entscheiden; GPU-Tag oder nur auf
  Wurffenstern.
- **Erwarteter Gewinn:** +3 bis +6 Punkte über dem besten Einzelnetz. Das ist auf hr1 + hrp1
  gemessen; für Scratch-Folds ist es eine Annahme.

### 5. Höhere Ausgabeauflösung (Modal, einmal)

- **Was:** Ausgabe mit Stride 2 statt 4 (feinere Peaks für kleine, ferne Bälle). Inferenz mit
  1280 px statt 960 px im Produkt prüfen; das ist nur Messung, ohne neues Training.
- **Aufwand:** ein Lauf. Pro Schritt etwa 1,5- bis 2-mal teurer, auf einer T4 in 9,5 h also zu
  wenig Schritte. Darum Modal mit A10G (etwa 1,1 USD/h, 12 h ≈ 13 USD), innerhalb der 20 USD.
- **Erwarteter Gewinn:** +1 bis +3 Punkte, nur bei kleinen Bällen. Unsicher; nur, wenn Schritt 0
  zeigt, dass kleine oder ferne Bälle ein grosser Fehleranteil sind.

### 6. Mehr Zeitkontext (später)

- **Was:** 5 statt 3 Frames, ein Bewegungskanal nach der Kamera-Registrierung, ein
  Sichtbarkeits-Kopf (TOTNet-Ideen).
- **Warum später:** grösserer Umbau mit neuer Exportkette und Produktanpassung. Lohnt erst, wenn
  der Test 2 bis 3 Punkte auflösen kann und die Schritte 1 bis 4 ausgeschöpft sind.
- **Erwarteter Gewinn:** offen. Die Literatur zeigt Gewinne vor allem bei Verdeckung.

## Zusammenfassung Aufwand und Kosten

| Schritt | Arbeit | GPU | Kosten | erwartet |
|---|---|---|---|---|
| 0 Test erweitern | ~1 Tag LLM-Labels | keine | 0 | Messbarkeit |
| 1 Mischung neu | Skript anpassen | 2 × T4 9,5 h Kaggle | 0 | +2 bis +4 |
| 2 neue Labels | 3 bis 5 Tage LLM-Labels | 1 × T4 Kaggle | 0 | +4 bis +8 |
| 3 harte Beispiele | klein (mit 2) | in 2 | 0 | +1 bis +3 |
| 4 Ensemble 2 Folds | 2 Läufe | 2 × T4 Kaggle | 0 (Produkt: CPU ×2) | +3 bis +6 |
| 5 Stride 2 | 1 Lauf | Modal A10G ~12 h | ~13 USD | +1 bis +3 |
| 6 5 Frames | grösserer Umbau | später | | offen |

Die Gewinne sind Schätzungen und addieren sich nicht einfach. Ziel: ein lizenzfreies Netz (oder
Ensemble) über hr1 auf dem erweiterten Ball-Test, CI der Differenz zu hr-nods über 0. Realistisch
erscheint das mit den Schritten 0 bis 4.

Kaggle: nur ein eigener Analyse-Kernel gleichzeitig, mit Präfix `handball-ml-`. Die
observe-Warteschlange (5 CPU-Plätze) bleibt unberührt; Training nutzt das GPU-Kontingent.

## Lizenzen

- **Gewichte:** BallHR von Grund auf, eigener Code, also eigen. Kein Start aus WASB- oder
  DeepSport-Gewichten. hrp-Varianten erst nach Klärung der timm-ImageNet-Gewichte.
- **Daten:**
  - eigene Labels (Owner, LLM mit Owner-Prüfung);
  - OWLv2-Pseudo-Labels (Lehrer Apache-2.0);
  - TeamTrack (MIT; die Ball-Labels sind rechtlich offen, darum die Ablation in Schritt 1).
- **LLM-Labels:** Ausgaben gehören dem Nutzer (kommerzielle Bedingungen von Anthropic). Als
  LLM-Labels gekennzeichnet, mit Hash eingefroren.
- **Videos der Bibliothek:** öffentliche Übertragungen, schon in D7 bis D13 genutzt. Eine
  Rechtsfrage für Lukas bleibt, ob Training auf fremden Übertragungen für ein kommerzielles Produkt
  zulässig ist; sie betrifft auch hr-nods.
- **`infra/model-licences.json`:** Einträge kommen mit jeder neuen Gewichtsdatei (Rolle, Daten,
  Lizenz, Status, Quelle). Neue Schlüssel bekommen in diesem Plan noch keinen Eintrag, weil es
  noch keine Dateien gibt.

## Was die Hauptsitzung entscheiden soll

1. Schritt 0 und 1 sofort, gratis und klein?
2. Schritt 2 mit Pilot auf 2 Spielen, dann Freigabe des grossen Labelings?
3. Ensemble im Produkt: ist doppelte Ball-Inferenz auf CPU tragbar, oder nur auf Wurffenstern?
4. Modal-Lauf für Stride 2 (etwa 13 USD) erst nach Schritt 0?

## Kurswechsel 30.11.: ohne Lizenzgrenzen

Lukas (über die Hauptsitzung): Lizenzen sind bis auf Weiteres nicht relevant, es zählt nur, ob die
Erkennung für ein nutzbares Produkt reicht. Damit sind DeepSport, SportsMOT, WASB-Gewichte, DINOv3
und Destillation aus hr1/hrp1 erlaubt. Neue Gewichte kommen im Register als test-only.

- Die TeamTrack-Ablation (`handball-ml-hr-nods-nott`) war rein lizenzgetrieben und ist hinfällig.
  Die Kaggle-CLI hat keinen Stopp-Befehl, und Löschen ist Lukas vorbehalten. Der Lauf endet darum
  von selbst nach dem 9,5-h-Budget und wird nicht ausgewertet.

**Regel für den Vergleich ohne Training, festgelegt vor der Messung:**
- Messung auf `ml/gold/data/ball_val1_labels.json` (78 Bälle, 54 ohne Ball) mit
  `ml/gold/eval_ball_test2.py --labels`. Kein Ball-Test 1 oder 2.
- Kandidaten: hr1, hrp1, das Ensemble hr1 + hrp1, dazu fertige Fremdgewichte (WASB), falls ohne
  Training lauffähig.
- Basis hr-nods: top-1 in 12 px 70,5 %, Fehlalarme bei 0,5 3,7 %.
- Ein Kandidat wird Produkt-Kandidat, wenn top-1 in 12 px mindestens 5 Punkte über hr-nods liegt
  (≥ 75,5 %) und die Fehlalarme bei 0,5 höchstens 5 Punkte höher sind. Unter mehreren gewinnt das
  höchste top-1.
- Ein Einzelnetz geht dem Ensemble vor, wenn es höchstens 2 Bälle (2,6 Punkte) darunter liegt.
  Grund: Das Ensemble verdoppelt die CPU-Zeit (Entscheid der Hauptsitzung vom 26.11.).
- Erfüllt keiner die Regel, bleibt hr-nods, und es folgt Schritt 2 mit einem Training auf allen
  Daten inklusive DeepSport.

**Ergebnis (30.11.) auf `ball_val1`, Regel vorab committet (63046eef):**

| Netz | top-1 in 12 px | CI | gefunden bei 0,5 | Fehlalarme bei 0,5 / 0,3 |
|---|---|---|---|---|
| hr-nods | 70,5 % | 57,7–80,8 | 62,8 % | 3,7 % / 11,1 % |
| hr1 | 70,5 % | 54,4–81,8 | 65,4 % | 5,6 % / 16,7 % |
| hrp1 | **84,6 %** | 72,6–93,6 | 76,9 % | 9,3 % / 18,5 % |
| hr1 + hrp1 | **84,6 %** | 72,9–93,4 | 73,1 % | 5,6 % / 11,1 % |

- Paarweise gegen hr-nods: hrp1 findet 13 Bälle, die hr-nods verfehlt, und verfehlt 2, die hr-nods
  findet. Das Ensemble kommt auf 12 zu 1. hr1 gegen hr-nods steht 7 zu 7.
- **Nach der Regel ist das Ensemble der Produkt-Kandidat:** +14,1 Punkte, Fehlalarme +1,9.
- hrp1 allein hat dasselbe top-1, liegt bei den Fehlalarmen aber 5,6 Punkte über hr-nods, also
  über der Grenze von 5 Punkten. Das ist ein Frame mehr (5 von 54 statt höchstens 4).
- Ins Produkt (Staging, `infra/terraform/azure/variables.tf`, im Register als test-only gelistet):
  - GPU-Job: das Ensemble hr1 fp16 + hrp1 uint8.
  - CPU-App: hrp1 allein. Das Ensemble verdoppelt die CPU-Zeit und war auf der CPU abgelehnt; das
    top-1 von hrp1 ist gleich hoch.
- Vorbehalt: Gemessen wurde mit den PyTorch-Gewichten auf 1280 px. Im Produkt laufen die
  ONNX-Dateien (fp16 bzw. uint8) auf 960 px. Ein Abgleich auf dem Produktpfad steht aus.
- **WASB nicht gemessen:** Gewichte (Basketball) und Code liegen bereit. Ausführen von
  heruntergeladenem Fremdcode wurde in dieser Sitzung aber nicht freigegeben, auch nicht mit
  `weights_only=True`. Es braucht dafür Lukas' ausdrückliches OK.
- Einordnung: Der grosse Unterschied liegt zwischen hrp1 (ImageNet-Start, timm hrnet_w18) und den
  von Grund auf trainierten BallHR-Netzen, nicht bei DeepSport. hr1 und hr-nods sind gleich gut.
  Für ein neues Training ist darum hrp mit allen Daten der naheliegende Kandidat.

**Abgleich auf dem Produktpfad (30.11.)**, `ml/gold/eval_ballnet_product.py`: `BallNet` mit den
ONNX-Dateien, Lücke und Peak-Wahl wie im Produkt, auf `ball_val1`.

| Konfiguration | 960 px (heute Staging) | 1280 px |
|---|---|---|
| hr-nods uint8 (bisher GPU) | 56,4 % | 70,5 % |
| hr-nods fp16 (bisher CPU) | 56,4 % | |
| hrp1 fp16 (neu CPU) | 76,9 % | 84,6 % |
| hrp1 uint8 | | 84,6 % |
| hr1 fp16 + hrp1 uint8 (neu GPU) | 75,6 % (Fehlalarme 1,9 %) | 83,3 % (Fehlalarme 5,6 %) |

- Der Gewinn kommt im Produkt an: +20 Punkte bei 960 px (17 Bälle gewonnen, 1 verloren).
- Bei 1280 px sind die ONNX-Dateien identisch mit PyTorch. Der Abstand kommt also allein von der
  Eingabebreite: 960 px kostet auf Einzelbildern 8 bis 14 Punkte.
- Laut `settings.py` war das auf Gold v1 mit Tracking nur 1,8 Punkte (63,5 gegen 65,3 %). Der
  Tracker fängt also einen Teil davon auf.
- Staging setzt 960 px in der CPU-App (`main.tf`) und im GPU-Image (`Dockerfile.cuda`). Auf der
  GPU wäre 1280 px billig; das zu ändern ist Sache der Hauptsitzung.

## Obergrenze «perfekter Ball» auf Gold v1 (30.11.)

`ml/integration/perfect_ball_gold.py`, Ergebnis in
`ml/integration/results/perfect_ball_gold_v1.json`. Gold v1 dev (42 Clips à 8 s), 678 Ballpunkte
auf Detektionsbildern (303 gehalten, 375 frei). Produktkette: `observe` (YOLOX-s und Ballnetz je
jedes 3. Bild), `ball_path_v2`, `ballpossession.holder`. Frage: Wie viel vom Ballhalter geht am
Ballnetz verloren, und wie gut ist der Halter-Schritt mit perfektem Ball?

| | hr-nods 960 | hrp1 960 | hrp1 1280 |
|---|---|---|---|
| Ballpfad innert 12 px, alle | 56,5 % | 68,0 % | 67,4 % |
| Ballpfad innert 12 px, gehalten | 52,1 % | 65,7 % | 67,0 % |
| Gehalten mit Gold-Halter (n = 281): Netz findet denselben Halter | 55,9 % | 69,4 % | 75,4 % |
| davon bei Pfad-Treffer | 97,9 % | 96,2 % | 98,4 % |
| davon bei Pfad-Fehler | 12,3 % | 18,6 % | 25,0 % |
| Halter-Entscheid gleich wie mit Gold-Ball, alle | 65,2 % | 72,4 % | 75,7 % |
| Sekunden `observe` pro Videominute (CPU, inkl. YOLOX) | 341 | 377 | 515 |

- **Mit perfektem Ball** findet der Halter-Schritt auf gehaltenen Bällen in 92,7 % einen Halter.
  Trifft der Ballpfad, ist es zu 96 bis 98 % derselbe Halter wie mit dem Gold-Ball. Der
  Halter-Schritt ist also nicht der Engpass.
- **Der Verlust liegt beim Ballnetz:** Etwa ein Drittel der Pfadpunkte liegt daneben, und dann
  stimmt der Halter nur noch in 12 bis 25 %. Mit hrp1 gehen so 25 bis 31 Punkte Halter-Übereinstimmung
  verloren.
- **Steigung:** hr-nods → hrp1 (960 px) bringt +11,5 Punkte Ballpfad und +13,5 Punkte Halter auf
  gehaltenen Bällen. Ein Punkt Ball ist hier also gut ein Punkt Halter.
- **960 gegen 1280 px mit Tracking:** Der Pfad ist gleich gut (68,0 gegen 67,4 %), der Halter auf
  gehaltenen Bällen aber +6 Punkte (69,4 gegen 75,4 %). 1280 px kostet auf dieser CPU 37 % mehr
  Laufzeit (377 gegen 515 s pro Videominute, mit YOLOX).
- Freie Bälle: Mit Gold-Ball bekommt ein freier Ball in 36,8 % trotzdem einen Halter (Ball nahe
  bei Spielern). Das ist eine Eigenschaft der Halter-Regel, nicht des Netzes.
- Vorbehalt: 42 Clips, keine Bootstrap-Intervalle; die Punkte innerhalb eines Clips hängen
  zusammen. Die Unterschiede von 6 Punkten (960/1280) sind darum nur ein Hinweis.
- Folgerung: Weitere GPU-Stunden gehören ins Ballnetz (hrp mit allen Daten), nicht in den
  Ballhalter.

## Destillation: neu minen mit hr1 + hrp1, dann hrp3 (30.11.)

hrp1 ist bereits «hrp mit allen Daten inklusive DeepSport»: Der Kernel nutzt DeepSport, TeamTrack,
OWLv2, Roboflow, Peaks, die LLM-Clip-Labels und die gemineden Tiles. Dasselbe Rezept nochmals zu
trainieren bringt nichts Neues (hrp2, die Fortsetzung, war auf Gold schlechter). Neu erlaubt ist die
Destillation. Die gemineden Tiles aller Trainings seit Runde 6 stammen vom Netz aus Runde 3 (etwa 65
bis 70 % echte Bälle, 6 Hallen, darunter die Messhallen Uznach, Leimental, Eisenach und Wetzlar).

- **Mining** (`ml/ball/kaggle/mine_hrp_push.py`, Kernel `handball-ml-mine-hrp`):
  - `mine_gpu.py`, aber mit dem Ensemble hr1 + hrp1 über die Segment-Bibliothek (`handball-segs-*`);
  - eine Sequenz pro Spiel und Runde, höchstens 3000 Bilder pro Sequenz, Zeitdeckel 3,5 h (GPU-Kontingent), ein Spiel nach dem anderen, bis der Deckel greift;
  - ausgeschlossen: die Spiele von Ball-Test 2 samt Heimhallen, die Spiele von Test 1, jedes Spiel
    mit einer Halle von Test 1 im Namen (deckt die 17 `ball_val1`-Spiele ab), die `ball_val1`-Spiele
    namentlich, die Spiele des Wurf-Endtests, `not_handball.json`.
- **Training** (`ml/ball/kaggle/train_hrp3_push.py`, Kernel `handball-ml-hrp3`): der hrp1-Kernel,
  die alten gemineden Tiles durch die neuen ersetzt. Die OWLv2-Prüfung bleibt, mit 1,0 statt 0,5 h.
  Sonst alles wie hrp1.

**Regel, festgelegt vor der Messung:**
- Messung auf `ball_val1` (78 Bälle, 54 Bilder ohne Ball), kein Ball-Test 1 oder 2.
- Einzelnetz (`eval_ball_test2.py --labels`, 1280 px): hrp3 ersetzt hrp1, wenn top-1 in 12 px
  mindestens 3 Bälle über hrp1 liegt (mindestens 69 von 78; hrp1: 66) und die Fehlalarme bei 0,5
  höchstens 1 Bild höher sind (höchstens 6 von 54; hrp1: 5).
- Zusätzlich auf dem Produktpfad (`eval_ballnet_product.py`, 960 px) nicht schlechter als hrp1
  (76,9 %).
- Ensemble für den GPU-Job: hr1 + hrp3 ersetzt hr1 + hrp1 nach derselben Regel (hr1 + hrp1: 66 Bälle,
  3 Fehlalarm-Bilder).
- Ehrlich: 3 Bälle sind innerhalb des Intervalls von `ball_val1`. Ein Bestehen ist ein Hinweis;
  danach folgt die Messung mit Tracking auf Gold v1 (Entwicklungsset) als Zweitblick.

**Ergebnis (1.12.) auf `ball_val1`**, `ml/integration/results/ballnet_hrp3_val.json`:

| Netz | top-1 in 12 px (1280 px) | Fehlalarme bei 0,5 | Produktpfad 960 px |
|---|---|---|---|
| hrp1 | 84,6 % (66) | 9,3 % (5) | 76,9 % (60) |
| hrp3 | 71,8 % (56) | 13,0 % (7) | 74,4 % (58) |
| hr1 + hrp1 | 84,6 % (66) | 5,6 % (3) | |
| hr1 + hrp3 | 78,2 % (61) | 7,4 % (4) | |

- **Nach der Regel bleibt hrp1** (und für den GPU-Job hr1 + hrp1). hrp3 verliert 12 Bälle und
  gewinnt 2; das Ensemble mit hrp3 verliert 6 und gewinnt 1.
- Mining: 41 Sequenzen aus 41 Spielen, 55 454 Tiles, 7 294 Tracklets. OWLv2 bestätigte 2 070
  (31 %); daraus wurden 8 885 positive Tiles, gegenüber den alten gemineden Tiles aus Runde 3.
  Training: 12 274 Schritte, so viele wie hrp1.
- Mögliche Gründe, nicht geprüft:
  - Die neuen Tiles sind Bälle, die hr1 + hrp1 schon finden. Das Netz lernt damit nichts Neues und
    verliert die Vielfalt der alten Tiles.
  - Die alten Tiles stammten aus Uznach, Leimental und Eisenach. Die Validierungsspiele sind
    Leimentaler Auswärtsspiele; ihr Wegfall könnte auf `ball_val1` mehr kosten als anderswo.
  - Ein einzelner Lauf schwankt; hrp2 lag auf Gold 3 Punkte unter hrp1.
- Folgerung: Destillation in dieser Form bringt nichts. Der nächste Hebel bleibt Schritt 2:
  geprüfte neue Labels auf schweren Szenen (Ball in der Hand, Würfe), die das Ensemble heute
  verfehlt.
