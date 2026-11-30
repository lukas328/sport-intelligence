import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";
import { withShotReview, type ShotReviewBody } from "../src/lib/shot-candidates";
import { shotList } from "./fixtures/shots";
import { MATCH_VIDEO } from "./global-setup";
import { clubByHand, chooseVideo, expectAccessible, follow, register, uniqueEmail } from "./helpers";

// Shot review beside the video (Würfe): the video is uploaded for real, the candidate list and the
// review answers come from a recorded list (fixtures/shots.ts) kept in step like the API keeps it.
test("court from the hall: Passt moves on; shot review: Enter takes the report entry, 1 + G, X, undo", async ({ page }, info) => {
  test.skip(info.project.name !== "chromium", "runs once");
  test.setTimeout(300_000);

  let list = shotList();
  const reviews: ShotReviewBody[] = [];
  await page.route("**/v1/orgs/*/matches/*/shot-candidates", (route) =>
    route.fulfill({ contentType: "application/json", body: JSON.stringify(list) }),
  );
  await page.route("**/v1/orgs/*/matches/*/goal-candidates/*/review", (route) => {
    const id = route.request().url().split("/").at(-2)!;
    const body = route.request().postDataJSON() as ShotReviewBody;
    reviews.push(body);
    list = withShotReview(list, id, body);
    return route.fulfill({ contentType: "application/json", body: JSON.stringify(list.candidates.find((c) => c.id === id)) });
  });

  // the court was carried over from an earlier video of the same hall and waits for a look
  let courtSource = "heuristic";
  const H = [[30.9, 37.6, 21.8], [0, 7.35, 470.6], [0, 0.0588, 1]];
  const logo = readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), "fixtures", "logo.png"));
  await page.route("**/v1/orgs/*/videos/*/panorama", (route) => route.fulfill({ contentType: "image/png", body: logo }));
  await page.route("**/v1/orgs/*/videos/*/calibration/confirm", (route) => {
    courtSource = "user_correction";
    return route.fulfill({ contentType: "application/json", body: JSON.stringify({ calibration_id: "c", source: courtSource }) });
  });
  await page.route("**/v1/orgs/*/videos/*/analysis", (route) =>
    route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        status: "ready",
        calibration: { homography: H, image_size: [1280, 720], confidence: 0.8, reprojection_px: 2, source: courtSource, created_at: "2026-11-09T10:00:00Z" },
        calibration_info: { method: "hall", hall_match: "floor" },
        camera: "fixed",
        panorama: { width: 1280, height: 720 },
        hall: { name: "Sporthalle Schilfmatt", source: "match", calibrated_videos: 2 },
        tracks: [], chunk_ms: null, chunks: null, fps: 50, detector: "yolo", elapsed_s: 40, formations: [], auto_events: null, error: null, needs_calibration: false,
      }),
    }),
  );

  await register(page, uniqueEmail("shots"), "Coach Würfe");
  await clubByHand(page, "HC Würfe");
  await page.getByLabel("Teamname").fill("Herren 1");
  await page.getByRole("button", { name: "Zum Team" }).click();
  await follow(page, page.getByRole("link", { name: "Spiele", exact: true }).first(), /\/matches$/);
  await page.getByLabel("Gegner", { exact: true }).fill("TV Testdorf");
  await page.getByRole("button", { name: "Spiel anlegen" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("TV Testdorf");
  await chooseVideo(page, MATCH_VIDEO);
  await expect(page.getByTestId("player").filter({ visible: true })).toBeVisible({ timeout: 180_000 });

  // court from the hall: one look at the orange lines, "Passt", and on to the next open step
  // the setup by hand sits behind one toggle; its questions are asked in Prüfen (UX test B10)
  // without goals on the stage the video tab shows the plain video first (UX test N04)
  if (await page.getByTestId("open-bench").isVisible()) await page.getByTestId("open-bench").click();
  await page.getByTestId("setup-toggle").click();
  await page.getByTestId("step-court").click();
  await expect(page.getByText("Spielfeld aus einem früheren Video derselben Halle übernommen (Sporthalle Schilfmatt). Liegen die orangen Linien")).toBeVisible();
  await expect(page.getByTestId("court-preview")).toBeVisible();
  await expect(page.getByTestId("step-court")).toContainText("bitte prüfen");
  // the workbench's steps after the upload stay accessible (audit of the steps after the upload)
  await expectAccessible(page);
  await page.getByTestId("court-confirm").click();
  await expect(page.getByTestId("step-kickoff")).toHaveAttribute("aria-selected", "true");
  await expect(page.getByTestId("step-court")).toContainText("bestätigt");

  // the tool sits beside the events once there are shot candidates; with a report, its moments first
  await page.getByTestId("step-shots").click();
  const panel = page.getByTestId("shot-candidates");
  await expect(panel.getByRole("heading", { name: "Würfe prüfen" })).toBeVisible();
  // the report against the video as one row of counts
  const report = page.getByTestId("shot-candidates-report");
  await expect(report).toContainText("Spielbericht: 24 Würfe");
  for (const [label, n] of [["im Video bestätigt", "0"], ["vorgeschlagen", "1"], ["ohne Stelle im Video", "2"], ["ausserhalb des Videos", "21"]] as const) {
    await expect(report.locator("dl > div").filter({ has: page.getByText(label, { exact: true }) }).locator("dd")).toHaveText(n);
  }
  await expect(page.getByTestId("shot-accept")).toContainText("Parade, Wurf von #14 Kurt Beispiel (TV Testdorf)");
  // one count: the report's moment first, the other open ones after it
  await expect(page.getByTestId("shot-candidate-focus")).toContainText("1 von 1 mit Spielbericht · 2 weitere offen");
  // no throw-off yet: the times are the report's, one click leads to the throw-off step
  await expect(page.getByTestId("shot-candidates-kickoff")).toContainText("Der Anwurf fehlt noch");
  await expectAccessible(page);

  // Enter on the moment takes the report's entry (player and outcome pinned to the video)
  const rows = panel.getByTestId("shot-candidate-row");
  await expect(rows).toHaveCount(1);
  await rows.first().focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("shot-candidates-said")).toContainText("1. HZ 12:45: Parade, Wurf von #14 Kurt Beispiel (TV Testdorf) aus dem Spielbericht.");
  expect(reviews.at(-1)).toEqual({ status: "confirmed" });

  // the report's moments are done: the open ones follow, and the video goes to the next one
  // (paused at its lead-in: 12 s minus 6 s); a team first, then the outcome
  await expect(rows).toHaveCount(2);
  const video = page.getByTestId("video");
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => Math.round(v.currentTime))).toBe(6);
  await rows.first().focus();
  await page.keyboard.press("g");
  await expect(panel.getByText("Erst das Team wählen: 1 oder 2.")).toBeVisible();
  await page.keyboard.press("1");
  await page.keyboard.press("g");
  await expect(page.getByTestId("shot-candidates-said")).toContainText("1. HZ 12:52: Tor HC Würfe.");
  expect(reviews.at(-1)).toEqual({ status: "confirmed", side: "own", outcome: "goal" });

  // the last one in the full-screen review: its clip plays by itself, the keys work at once;
  // X: not a shot; U takes it back
  await expect(rows).toHaveCount(1);
  await page.getByTestId("shots-review-open").click();
  const review = page.getByRole("dialog", { name: "Würfe prüfen" });
  await expect(review).toContainText("1 offen");
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => !v.paused)).toBe(true);
  await page.keyboard.press("x");
  await expect(page.getByTestId("shot-candidates-said")).toContainText("1. HZ 13:00: Kein Wurf.");
  await expect(review).toContainText("0 offen");
  await expect(panel.getByText("Alle Würfe sind geprüft.")).toBeVisible();
  await panel.getByRole("button", { name: "Rückgängig", exact: true }).click();
  await expect(rows).toHaveCount(1);
  expect(reviews.at(-1)).toEqual({ status: null });
  await expectAccessible(page);
  // Escape leaves the full screen
  await page.keyboard.press("Escape");
  await expect(review).toHaveCount(0);

  // «Würfe schnell prüfen» in Prüfen, on a phone: the open shot as a short clip with four big
  // answers, through the same review (one truth); a team first, then 1 to 4; undo takes it back
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(page.url().replace(/(\/matches\/[^/?#]+).*$/, "$1/check?shots=1"));
  const quick = page.getByTestId("shot-quick");
  await expect(quick.getByTestId("shot-quick-count")).toHaveText("1 von 1");
  await expect(quick.getByRole("heading", { name: "Wie endete der Wurf?" })).toBeVisible();
  // how far: what is still open (the most likely first; the coach sees when going on no longer pays)
  await expect(quick.getByTestId("shot-quick-tally")).toContainText("Noch 1 offen");
  for (const a of ["goal", "save", "miss", "none", "shot"]) await expect(quick.getByTestId(`shot-quick-${a}`)).toBeVisible();
  // a screen reader hears «Gehalten», not «Gehalten2»: the key is in aria-keyshortcuts
  for (const name of ["Tor", "Gehalten", "Daneben", "Kein Wurf"]) await expect(quick.getByRole("button", { name, exact: true })).toBeVisible();
  await page.keyboard.press("2");
  await expect(quick.getByTestId("shot-quick-error")).toContainText("Wähl zuerst, von welchem Team der Wurf ist.");
  await quick.getByTestId("shot-quick-side-own").click();
  // Space on a focused answer presses it (it does not replay the clip); the focus goes on to what
  // comes next, here the end
  await quick.getByTestId("shot-quick-save").focus();
  await page.keyboard.press(" ");
  await expect(quick.getByTestId("shot-quick-done")).toContainText("Alle Würfe geprüft");
  await expect(quick.getByRole("heading", { name: "Alle Würfe geprüft" })).toBeFocused();
  // the answer with how it was given and how long its question was on the screen (review log)
  expect(reviews.at(-1)).toMatchObject({ status: "confirmed", side: "own", outcome: "save", via: "tap" });
  expect(reviews.at(-1)!.shown_ms).toBeGreaterThan(0);
  await quick.getByTestId("shot-quick-undo").click();
  await expect(quick.getByTestId("shot-quick-count")).toHaveText("1 von 1");
  expect(reviews.at(-1)).toEqual({ status: null });
  // W: a shot whose outcome cannot be seen
  await page.keyboard.press("w");
  await expect(quick.getByTestId("shot-quick-done")).toBeVisible();
  expect(reviews.at(-1)).toMatchObject({ status: "confirmed", side: "own", outcome: "unknown", via: "key" });
  await quick.getByTestId("shot-quick-undo").click();
  await expect(quick.getByTestId("shot-quick-count")).toHaveText("1 von 1");
  await expectAccessible(page);
});
