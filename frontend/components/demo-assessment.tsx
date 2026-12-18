"use client";

import { useState } from "react";
import { FileHeart, FileText, MessageSquareText } from "lucide-react";
import { api, explain, type Model } from "../lib/api";
import { Results, type OpenCare } from "./results";
import { PageHeading, Status } from "./ui";

type Scenario = "report" | "symptoms";

export function DemoAssessment({ mode, openCare }: {mode: Scenario; openCare: OpenCare}) {
  const [scenario, setScenario] = useState(mode);
  const [result, setResult] = useState<Model<"CompletedAssessment">>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function assess() {
    setBusy(true); setError("");
    try {
      setResult(await api<Model<"CompletedAssessment">>(`/demo/examples/${scenario}`));
    } catch (cause) { setError(explain(cause)); }
    finally { setBusy(false); }
  }

  return <>
    <PageHeading title="New assessment">Explore a fictional report or symptom description.</PageHeading>
    <div className="stack intake-width">
      <div className="view-switch" aria-label="Example type">
        <button type="button" aria-pressed={scenario === "report"} disabled={busy} onClick={() => {setScenario("report"); setResult(undefined); setError("");}}><FileText size={17} />Sample report</button>
        <button type="button" aria-pressed={scenario === "symptoms"} disabled={busy} onClick={() => {setScenario("symptoms"); setResult(undefined); setError("");}}><MessageSquareText size={17} />Sample symptoms</button>
      </div>
      <section className="panel stack">
        <h2>{scenario === "report" ? "Fictional laboratory report" : "Fictional symptom description"}</h2>
        {scenario === "report" ? <dl className="details-list">
          <dt>Sample test</dt><dd>HbA1c</dd><dt>Value</dt><dd>6.1%</dd><dt>Printed reference range</dt><dd>4.0–5.6%</dd><dt>Flag</dt><dd>High</dd>
        </dl> : <p>I have had a mild runny nose, sneezing, and a sore throat for two days.</p>}
        <p className="muted">This example contains no patient data. Explore the suggested specialist and directory links.</p>
        <button className="button primary" type="button" disabled={busy} onClick={assess}><FileHeart size={17} />{busy ? "Checking…" : "See sample assessment"}</button>
      </section>
      {error && <Status message={error} />}
      {result && <Results key={result.assessmentId} result={result} openCare={openCare} demo />}
    </div>
  </>;
}
