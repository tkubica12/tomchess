import { t } from "../i18n";

/** "10+5" spelled out for a beginner: "10 min + 5 s za tah". */
export function tempoText(label: string): string {
  const [base, increment] = label.split("+");
  return increment === undefined ? label : t("tc.explain", { min: base, inc: increment });
}

/** A tempo such as "10+5"; the plus is set in the text face so it stays legible in wide display type. */
export function Tempo({ label }: { label: string }) {
  const [base, increment] = label.split("+");
  if (increment === undefined) return <>{label}</>;
  return (
    <>
      {base}
      <span className="tc-plus">+</span>
      {increment}
    </>
  );
}
