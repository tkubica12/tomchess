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
