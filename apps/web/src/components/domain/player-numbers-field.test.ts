import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { NextIntlClientProvider } from "next-intl";
import { createElement, type ComponentProps } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import deCH from "../../../messages/de-CH.json";
import en from "../../../messages/en.json";
import fr from "../../../messages/fr.json";
import { PlayerNumbersField } from "./player-numbers-field";

// Plan «Rückennummern auf der CPU aus»: on a CPU analysis worker the shirt numbers double the
// analysis time, so a match asks for them; with a GPU they are always read and nothing is shown.
function render(option: boolean | null, checked = false, messages: Record<string, unknown> = deCH, locale = "de-CH"): string {
  const client = new QueryClient();
  if (option !== null) client.setQueryData(["public-config"], { player_numbers_option: option });
  const field = createElement(PlayerNumbersField, { checked, onChange: () => {} });
  return renderToStaticMarkup(
    createElement(QueryClientProvider, { client }, createElement(NextIntlClientProvider, { locale, messages, timeZone: "Europe/Zurich" } as ComponentProps<typeof NextIntlClientProvider>, field)),
  );
}
const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

describe("player numbers field", () => {
  it("offers the choice on a CPU worker, unticked unless the match asked", () => {
    const html = render(true);
    expect(text(html)).toContain("Spieler automatisch erkennen (dauert etwa doppelt so lange)");
    expect(text(html)).toContain("Erkennt Spieler über die Rückennummern; die Analyse dauert dann etwa doppelt so lange.");
    expect(html).toContain('type="checkbox"');
    expect(html).not.toContain("checked");
    expect(render(true, true)).toContain('checked=""');
  });

  it("shows nothing with a GPU worker or while the configuration is unknown", () => {
    expect(render(false)).toBe("");
    expect(render(null)).toBe("");
  });

  it("speaks English and French", () => {
    expect(text(render(true, false, en, "en"))).toContain("Recognise players automatically (takes about twice as long)");
    expect(text(render(true, false, fr, "fr"))).toContain("Reconnaître les joueurs automatiquement");
  });
});
