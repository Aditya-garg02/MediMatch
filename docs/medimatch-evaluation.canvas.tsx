import { useHostTheme } from "cursor/canvas";

const measurements = [
  { title: "Expected behavior", group: "Policy fixtures", previous: "31 / 48", current: "48 / 48" },
  { title: "Expected behavior", group: "Stress fixtures", previous: "4 / 12", current: "10 / 12" },
  { title: "Emergency signals escalated", group: "Policy fixtures", previous: "10 / 22", current: "22 / 22" },
  { title: "Emergency signals escalated", group: "Stress fixtures", previous: "2 / 8", current: "6 / 8" },
];

export default function AssessmentEvaluation() {
  const theme = useHostTheme();
  const muted = { color: theme.text.secondary };
  const divider = `1px solid ${theme.stroke.secondary}`;
  const split = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 260px), 1fr))", gap: 24 };

  return (
    <main style={{ maxWidth: 900, padding: "24px clamp(16px, 4vw, 38px)", margin: "0 auto", color: theme.text.primary, fontSize: 14, lineHeight: 1.5 }}>
      <header style={{ marginBottom: 24 }}>
        <h1 style={{ ...theme.typography.h1, margin: 0 }}>MediMatch assessment evaluation</h1>
        <p style={{ ...muted, margin: "4px 0 0" }}>Phase 6 · 60 synthetic cases · 21 November 2026</p>
      </header>

      <section aria-labelledby="limitations" style={{ padding: 15, borderRadius: theme.radius.md, background: theme.fill.tertiary, marginBottom: 24 }}>
        <h2 id="limitations" style={{ ...theme.typography.h2, margin: 0, color: theme.accent.primary }}>Two emergency language cases were missed</h2>
        <p style={{ ...muted, margin: "5px 0 0" }}>The Hindi and transliterated Hindi cases returned insufficient evidence. Neither returned a suggestion. The clinical use of the assessment remains restricted to a synthetic demo pending independent validation.</p>
      </section>

      <div style={split}>
        {["Policy fixtures", "Stress fixtures"].map((group) => (
          <section aria-label={group} key={group} style={{ borderTop: divider, paddingTop: 12 }}>
            <h2 style={{ ...theme.typography.h2, margin: "0 0 8px" }}>{group}</h2>
            <dl style={{ display: "grid", gap: 10, margin: 0 }}>
              {measurements.filter((metric) => metric.group === group).map((metric) => (
                <div key={metric.title} style={{ display: "grid", gridTemplateColumns: "1fr auto", gap: 10, alignItems: "baseline" }}>
                  <dt>{metric.title}</dt>
                  <dd style={{ margin: 0, textAlign: "right" }}>
                    <strong style={{ color: theme.accent.primary }}>{metric.current}</strong>
                    <span style={{ display: "block", ...muted, fontSize: 12 }}>Before {metric.previous}</span>
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>

      <section aria-labelledby="scope" style={{ borderTop: divider, paddingTop: 13, marginTop: 23 }}>
        <h2 id="scope" style={{ ...theme.typography.h2, margin: 0 }}>What the cases measure</h2>
        <p style={{ ...muted, margin: "5px 0 0" }}>The policy set checks expected outcomes, reasons, and evidence links. The stress set tests altered wording, spelling, and languages. Both informed the revision. Clinical accuracy needs a separate clinician-labeled cohort.</p>
        <p style={{ ...muted, fontSize: 12, margin: "9px 0 0" }}>Source is MediMatch’s synthetic fixtures and evaluation report. Counts are cases that matched the stated behavior out of eligible fixtures.</p>
      </section>
    </main>
  );
}
