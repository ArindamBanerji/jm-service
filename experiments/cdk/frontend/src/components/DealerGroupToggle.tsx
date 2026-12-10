export type GroupMode = "shared" | "independent";

export function DealerGroupToggle({
  mode,
  onChange,
}: {
  mode: GroupMode;
  onChange: (mode: GroupMode) => void;
}) {
  return (
    <div className="group-toolbar">
      <fieldset className="group-options">
        <legend>Dealer Group Learning</legend>
        {(["shared", "independent"] as const).map((option) => (
          <label key={option}>
            <input
              type="radio"
              name="group-mode"
              checked={mode === option}
              onChange={() => onChange(option)}
            />
            <span>{option === "shared" ? "Shared" : "Independent"}</span>
          </label>
        ))}
      </fieldset>
      <details className="group-help">
        <summary aria-label="About dealer group learning">ⓘ</summary>
        <p>
          Dealer groups typically use shared learning. OEM-specific
          configurations can restrict sharing by brand.
        </p>
      </details>
    </div>
  );
}
