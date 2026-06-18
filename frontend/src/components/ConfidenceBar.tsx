export function ConfidenceBar({ value }: { value: number }) {
  const pct = Math.round(value * 100);
  return (
    <div className="conf">
      <span className="conf__label">Confidence</span>
      <div className="conf__track">
        <div className="conf__fill" style={{ width: `${pct}%` }} />
      </div>
      <span className="conf__pct">{pct}%</span>
    </div>
  );
}
