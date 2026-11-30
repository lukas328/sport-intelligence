"use client";

import { useTranslations } from "next-intl";
import { Checkbox } from "@/components/ui/field";
import { usePlayerNumbersOption } from "@/lib/site-config";

/** «Spieler automatisch erkennen»: whether the analysis reads the shirt numbers of this match.
 * Shown only where it is a choice (a CPU analysis worker, `player_numbers_option`); with a GPU the
 * numbers are always read and nothing is shown. */
export function PlayerNumbersField({ checked, onChange }: { checked: boolean; onChange: (on: boolean) => void }) {
  const t = useTranslations("matchForm");
  if (!usePlayerNumbersOption()) return null;
  return (
    <div className="space-y-1">
      <Checkbox name="player_numbers" label={t("playerNumbers")} checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <p className="m-0 pl-6 text-sm text-ink-2">{t("playerNumbersHint")}</p>
    </div>
  );
}
