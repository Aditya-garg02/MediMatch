"use client";

import { useState } from "react";
import type { Model } from "../lib/api";

type Context = Model<"PatternContext">;
type Risk = Context["risks"][number];
const labels: Record<Risk, string> = {
  fever: "Fever or chills", flank_pain: "Pain in the side or back below the ribs",
  blood: "Visible blood in urine", pregnancy: "Pregnant or possibly pregnant", diabetes: "Diabetes",
  discharge: "Genital discharge or irritation", rapid_worsening: "Getting worse quickly",
  unknown: "Unsure", none: "None of these",
};

export function FollowUp({ group, busy, submit, back }: {
  group: string; busy: boolean; submit: (context: Context) => void; back: () => void;
}) {
  const [risks, setRisks] = useState<Risk[]>([]);
  const urinary = group === "urinary" || group === "pelvic";
  const options: Risk[] = urinary ? ["fever","flank_pain","blood","discharge","pregnancy","diabetes","rapid_worsening"] : ["fever","pregnancy","diabetes","rapid_worsening"];
  function toggle(key: Risk) {
    setRisks(old => old.includes(key) ? old.filter(x => x !== key) :
      key === "none" || key === "unknown" ? [key] : [...old.filter(x => x !== "none" && x !== "unknown"), key]);
  }
  return <form className="panel stack" onSubmit={event => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    submit({ageYears: Number(data.get("age")), sex: data.get("sex") as Context["sex"], duration: data.get("duration") as Context["duration"], risks});
  }}>
    <h2>A few questions about these symptoms</h2>
    <label>How old is the person in years? Use 0 for an infant.<input name="age" required type="number" min="0" max="120" /></label>
    <label>What was their sex at birth?<select name="sex" required defaultValue=""><option disabled value="">Choose</option><option value="female">Female</option><option value="male">Male</option><option value="unspecified">Prefer not to say</option></select></label>
    <label>How long have the symptoms lasted?<select name="duration" required defaultValue=""><option disabled value="">Choose</option><option value="under_2_days">Less than two days</option><option value="2_to_14_days">Two days to two weeks</option><option value="over_2_weeks">More than two weeks</option><option value="unknown">Unsure</option></select></label>
    <fieldset className="risk-options"><legend>Which of these apply now?</legend><div className="risk-grid">
      {[...options, "none" as const, "unknown" as const].map((key) => <label key={key} className={`risk-option ${risks.includes(key) ? "selected" : ""}`}>
        <input type="checkbox" checked={risks.includes(key)} onChange={() => toggle(key)} />
        <span>{labels[key]}</span>
      </label>)}
    </div></fieldset>
    <div className="button-row"><button className="button primary" disabled={busy || !risks.length}>See assessment</button><button type="button" className="button secondary" onClick={back}>Edit symptoms</button></div>
  </form>;
}
