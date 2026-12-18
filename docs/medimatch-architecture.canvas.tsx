import { useHostTheme } from "cursor/canvas";

const services = [
  ["Next.js", "OTP, intake, results, directory map, history and admin"],
  ["FastAPI", "Owner authorization, independent triage, Pydantic validation and search"],
  ["Worker", "Quarantine, Tesseract OCR, schema-checked parsing and deletion retries"],
  ["PostgreSQL + PostGIS", "Private records, spatial index, consent, audit and job state"],
  ["Private object store", "Encrypted report files with short-lived access"],
];

export default function MediMatchArchitecture() {
  const theme = useHostTheme();
  const section = { borderTop: `1px solid ${theme.stroke.secondary}`, paddingTop: 14 };
  const note = { margin: "4px 0 0", color: theme.text.secondary };
  const split = { display: "grid", gap: 20, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 250px), 1fr))" };

  return (
    <main style={{ maxWidth: 960, margin: "0 auto", padding: "24px clamp(16px, 4vw, 40px)", color: theme.text.primary, fontSize: 14, lineHeight: 1.5 }}>
      <header style={{ marginBottom: 22 }}>
        <h1 style={{ ...theme.typography.h1, margin: 0 }}>MediMatch architecture</h1>
        <p style={note}>Phase 1 · India-wide mobile web app · English-first · Synthetic portfolio demo</p>
      </header>

      <section style={{ background: theme.fill.tertiary, padding: 16, borderRadius: theme.radius.md, marginBottom: 22 }} aria-labelledby="safety">
        <h2 id="safety" style={{ ...theme.typography.h2, color: theme.accent.primary, margin: 0 }}>Emergency screening comes first</h2>
        <p style={note}>A current emergency signal triggers the India 112 call action and ends the assessment. Insufficient or ambiguous evidence triggers clarification or an unavailable result.</p>
      </section>

      <div style={split}>
        <section style={section} aria-labelledby="flow">
          <h2 id="flow" style={{ ...theme.typography.h2, margin: 0 }}>User flow</h2>
          <ol style={{ paddingLeft: 22, margin: "10px 0 0", display: "grid", gap: 8 }}>
            <li>Sign in by email OTP and review the privacy notice.</li>
            <li>Answer safety questions, then enter symptoms, confirm a voice transcript, or upload a report.</li>
            <li>Confirm report findings and recheck current symptoms.</li>
            <li>Review ranked possibilities, their evidence, urgency, recommended specialty and questions for a visit.</li>
            <li>Search by area or location within 1–50 km. Optionally save results and see comparable lab trends.</li>
          </ol>
        </section>
        <section style={section} aria-labelledby="services">
          <h2 id="services" style={{ ...theme.typography.h2, margin: 0 }}>Service boundaries</h2>
          <dl style={{ margin: "10px 0 0", display: "grid", rowGap: 3 }}>
            {services.map(([name, description]) => (
              <div key={name} style={{ paddingBottom: 6 }}>
                <dt style={{ fontWeight: 600 }}>{name}</dt>
                <dd style={{ margin: 0, color: theme.text.secondary }}>{description}</dd>
              </div>
            ))}
          </dl>
        </section>
      </div>

      <div style={{ ...split, marginTop: 22 }}>
        <section style={section} aria-labelledby="records">
          <h2 id="records" style={{ ...theme.typography.h2, margin: 0 }}>Data relationships</h2>
          <p style={note}>Users own reports and assessments. Reports contain extracted values. Assessments link ranked suggestions to the condition catalog.</p>
          <p style={note}>Doctors link to specialties, verified credentials and practice locations. Hospitals and clinics link to provider-source identifiers.</p>
        </section>
        <section style={section} aria-labelledby="providers">
          <h2 id="providers" style={{ ...theme.typography.h2, margin: 0 }}>Provider provenance</h2>
          <p style={note}>Google Places enriches facilities live. A national OpenStreetMap import supplies a facility fallback. Registry checks and clinic evidence verify individual doctors and practice details.</p>
        </section>
      </div>
    </main>
  );
}
