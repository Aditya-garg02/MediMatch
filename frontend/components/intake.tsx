"use client";

import { Check, FileHeart, FileText, LockKeyhole, MessageSquareText, RotateCcw, ShieldCheck, UploadCloud } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, assessmentDetails, explain, type Model } from "../lib/api";
import { FollowUp } from "./followup";
import { Results, type OpenCare } from "./results";
import { Empty, Emergency, Loading, PageHeading, Status } from "./ui";
import { Voice } from "./voice";

type Mode = "report" | "symptoms";
type Answer = Model<"SafetyAnswer">;
type Safety = Model<"SafetyScreen">["answers"];
const mildExample = "Synthetic demo: I have had a mild runny nose, sneezing, and a sore throat for two days.";
const symptomLabels: Record<string, string> = {
  dysuria: "Burning urination", haematuria: "Blood in urine",
  frequency: "Frequent urination", urgency: "Urgent need to urinate",
};
const prompts: [keyof Safety, string][] = [
  ["chestPain", "Chest pain or pressure"],
  ["strokeSigns", "Possible stroke signs, such as facial drooping or slurred speech"],
  ["severeBleeding", "Severe bleeding"],
  ["selfHarm", "Thoughts of suicide or self-harm"],
];
const kinds: Record<Model<"ReportKind">, string> = {
  lab_report: "Lab report", prescription: "Prescription", discharge_summary: "Discharge summary", other: "Other medical report",
};
type Draft = { action: "" | "confirm" | "reject" | "correct"; values: Model<"CorrectObservation">["values"] };

function readyForReview(report: Model<"Report">) {
  return report.status === "ready" || report.status === "needs_review";
}

export function Intake({ mode, user, syntheticOnly, sessionLoading, signIn, openCare }: {
  mode: Mode; user: Model<"User"> | null; syntheticOnly: boolean; sessionLoading: boolean; signIn: () => void; openCare: OpenCare;
}) {
  const [selectedMode, setSelectedMode] = useState<Mode>(mode);
  const [answers, setAnswers] = useState<Partial<Safety>>({});
  const [safety, setSafety] = useState<Model<"ScreenResult">>();
  const [notice, setNotice] = useState<Model<"PrivacyNotice">>();
  const [consents, setConsents] = useState<Model<"Consent">[]>([]);
  const [save, setSave] = useState(false);
  const [agree, setAgree] = useState(false);
  const [file, setFile] = useState<File>();
  const [kind, setKind] = useState<Model<"ReportKind">>("lab_report");
  const [symptoms, setSymptoms] = useState("");
  const [age, setAge] = useState("");
  const [sex, setSex] = useState<Model<"PatternContext">["sex"]>("unspecified");
  const [duration, setDuration] = useState<Model<"PatternContext">["duration"]>("unknown");
  const [externalExtraction, setExternalExtraction] = useState(false);
  const [symptomChoices, setSymptomChoices] = useState<string[]>([]);
  const [detailStatus, setDetailStatus] = useState("");
  const [voice, setVoice] = useState(false);
  const [report, setReport] = useState<Model<"Report">>();
  const [observations, setObservations] = useState<Model<"ObservationList">>();
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [editingFindings, setEditingFindings] = useState(false);
  const [result, setResult] = useState<Model<"AssessmentResult">>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [dragging, setDragging] = useState(false);
  const [revision, setRevision] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const processingStartedAt = useRef<Record<string, number>>({});
  const [processingSeconds, setProcessingSeconds] = useState(0);
  const retry = useRef<{action: string; key: string}>(null);

  function retryKey(action: string) {
    if (retry.current?.action === action) return retry.current.key;
    const key = crypto.randomUUID();
    retry.current = {action, key};
    return key;
  }

  function hasConsent(purpose: Model<"Purpose">) {
    return consents.some((item) => item.purpose === purpose && item.noticeVersion === notice?.version && item.granted);
  }

  const canSubmit = !!user && !sessionLoading && safety?.outcome === "continue" && hasConsent("intake_processing");

  useEffect(() => {
    const controller = new AbortController();
    const fragment = (symptoms.split(/[,.;\n]/).pop()?.trim() ?? "").slice(-100);
    const timer = setTimeout(() => {
      api<{items: string[]}>(`/symptoms/autocomplete?q=${encodeURIComponent(fragment)}`, {signal: controller.signal})
        .then(reply => setSymptomChoices(reply.items), () => {});
    }, 180);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [symptoms]);

  useEffect(() => {
    if (!result || result.outcome !== "suggestions" || result.syntheticExample) return;
    const controller = new AbortController();
    setDetailStatus("Loading more detail…");
    let extractionStatus = "";
    void assessmentDetails(result.assessmentId, controller.signal, event => {
      if (event.section === "result") setResult(event.value as Model<"AssessmentResult">);
      if (event.section === "extractionStatus" && typeof event.value === "string") extractionStatus = event.value;
      if (event.section === "complete") setDetailStatus(extractionStatus);
    }).catch(() => { if (!controller.signal.aborted) setDetailStatus("Extra detail is unavailable. Your quick assessment is shown."); });
    return () => controller.abort();
  }, [result?.assessmentId]);

  useEffect(() => {
    if (!user) return;
    const controller = new AbortController();
    Promise.all([api<Model<"PrivacyNotice">>("/privacy/notice", {signal: controller.signal}),
      api<Model<"Consent">[]>("/me/consents", {signal: controller.signal})]).then(([policy, choices]) => {
        setNotice(policy); setConsents(choices);
      }).catch((cause) => { if (!controller.signal.aborted) setError(explain(cause)); });
    return () => controller.abort();
  }, [user, revision]);

  useEffect(() => {
    if (!report || result || report.status === "failed" || readyForReview(report)) {
      setProcessingSeconds(0);
      return;
    }
    const started = processingStartedAt.current[report.id] ?? Date.now();
    processingStartedAt.current[report.id] = started;
    const update = () => setProcessingSeconds(Math.floor((Date.now() - started) / 1000));
    update();
    const timer = window.setInterval(update, 1000);
    return () => window.clearInterval(timer);
  }, [report?.id, report?.status, result]);

  useEffect(() => {
    if (!report || result || report.status === "failed" || readyForReview(report)) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api<Model<"Report">>(`/reports/${report.id}`, {signal: controller.signal}).then(setReport).catch((cause) => {
        if (!controller.signal.aborted) setError(explain(cause));
      });
    }, 1800);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [report, result]);

  useEffect(() => {
    if (!report || result || !readyForReview(report)) return;
    const controller = new AbortController();
    api<Model<"ObservationList">>(`/reports/${report.id}/observations`, {signal: controller.signal}).then((set) => {
      setObservations(set);
      setDrafts(Object.fromEntries(set.items.map((item) => [item.id, {
        action: item.confirmation === "unreviewed" ? "" : item.confirmation === "rejected" ? "reject" : "confirm",
        values: { testName: item.testName, rawValue: item.rawValue, rawUnit: item.rawUnit, referenceText: item.referenceText,
          rawAbnormalFlag: item.rawAbnormalFlag, observedOn: item.observedOn },
      }])));
    }).catch((cause) => { if (!controller.signal.aborted) setError(explain(cause)); });
    return () => controller.abort();
  }, [report, result, revision]);

  useEffect(() => {
    if (result?.outcome !== "pending") return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api<Model<"AssessmentResult">>(`/assessments/${result.assessmentId}`, {signal: controller.signal})
        .then(setResult).catch((cause) => { if (!controller.signal.aborted) setError(explain(cause)); });
    }, 1800);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [result]);

  async function perform(action: () => Promise<void>) {
    setBusy(true); setError("");
    try { await action(); }
    catch (cause) {
      setError(explain(cause));
      if (cause instanceof ApiError && cause.code === "screen_required") setSafety(undefined);
      if (cause instanceof ApiError && cause.code === "report_revision" && report) {
        const current = await api<Model<"Report">>(`/reports/${report.id}`).catch(() => undefined);
        if (current) setReport(current);
      }
    } finally { setBusy(false); }
  }

  function screen(event: FormEvent) {
    event.preventDefault();
    void perform(async () => {
      const reply = await api<Model<"ScreenResult">>("/intake/safety-screen", {method: "POST", json: {locale: "en-IN", answers}});
      setSafety(reply);
    });
  }

  async function consent(event: FormEvent) {
    event.preventDefault();
    if (!notice || !agree) return;
    await perform(async () => {
      const selected = await api<Model<"Consent">>("/me/consents/intake_processing",
        {method: "PUT", json: {noticeVersion: notice.version, granted: true}});
      setConsents((current) => [...current.filter((item) => item.purpose !== selected.purpose), selected]);
      if (save) {
        const history = await api<Model<"Consent">>("/me/consents/history", {method: "PUT", json: {noticeVersion: notice.version, granted: true}});
        setConsents((current) => [...current.filter((item) => item.purpose !== history.purpose), history]);
      }
    });
  }

  function chooseFile(picked?: File) {
    if (!picked) return;
    const issue = !/\.(pdf|jpe?g|png)$/i.test(picked.name) ? "Choose a PDF, JPG, or PNG file."
      : picked.size === 0 || picked.size > 15 * 1024 * 1024 ? "Choose a file between 1 byte and 15 MB." : "";
    setError(issue); setFile(issue ? undefined : picked); retry.current = null;
    if (issue && input.current) input.current.value = "";
  }

  async function upload(event: FormEvent) {
    event.preventDefault();
    if (!canSubmit || !file || safety?.outcome !== "continue") return;
    await perform(async () => {
      const form = new FormData();
      form.append("file", file);
      form.append("kind", kind); form.append("screenToken", safety.screenToken);
      const received = await api<Model<"Report">>("/reports", {
        method: "POST", body: form, key: retryKey(`upload:${kind}`),
      });
      processingStartedAt.current[received.id] = Date.now();
      setReport(received); setFile(undefined); retry.current = null;
    });
  }

  async function review(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!observations || !report) return;
    const fields = new FormData(event.currentTarget);
    const items: Model<"ObservationDecision">[] = [];
    for (const [id, decision] of Object.entries(drafts)) {
      if (!decision.action) return;
      items.push(decision.action === "correct" ? {id, action: "correct", values: {
        ...decision.values, observedOn: String(fields.get(`date-${id}`) ?? "") || null,
      }} : {id, action: decision.action});
    }
    await perform(async () => {
      setReport(await api<Model<"Report">>(`/reports/${report.id}/observations`, {
        method: "PUT", json: {revision: observations.revision, items},
      }));
      setEditingFindings(false);
    });
  }

  async function assess(event?: FormEvent, context?: Model<"PatternContext">) {
    event?.preventDefault();
    if (!canSubmit || safety?.outcome !== "continue") return;
    const common = {screenToken: safety.screenToken, locale: "en-IN"} as const;
    const optionalContext = context ?? (age !== "" ? {ageYears: Number(age), sex, duration, risks: ["unknown"] as const} : undefined);
    const body: Model<"AssessmentInput"> = report ? {...common, inputKind: "report", reportId: report.id, reportRevision: report.revision}
      : {...common, inputKind: "symptoms", symptoms: {text: symptoms.trim(), context: optionalContext ? {...optionalContext, risks: [...optionalContext.risks]} : undefined,
        externalExtraction: externalExtraction && hasConsent("external_processing"), source: voice ? "confirmed_voice" : "typed"}};
    await perform(async () => {
      setResult(await api<Model<"AssessmentResult">>("/assessments", {method: "POST", json: body,
        key: retryKey(`assessment:${JSON.stringify(body)}`)}));
      retry.current = null;
    });
  }

  function reset() {
    setExternalExtraction(false); setSafety(undefined); setAnswers({}); setReport(undefined); setResult(undefined); setObservations(undefined);
    setDrafts({}); setEditingFindings(false); setFile(undefined); setSymptoms(""); setVoice(false); setError(""); retry.current = null;
  }

  const emergency = safety?.outcome === "emergency" ? safety : result?.outcome === "emergency" ? result : null;
  if (emergency) return <><Emergency action={emergency.action} disclaimer={emergency.disclaimer} />
    <button className="button secondary spaced" onClick={reset}>Return to assessment start</button></>;
  if (result?.outcome === "insufficient" && result.followUpGroup) return <>
    {error && <Status message={error} />}
    <FollowUp group={result.followUpGroup} busy={busy} submit={ctx => {
      if (safety?.outcome !== "continue") { setResult(undefined); return; }
      void assess(undefined, ctx);
    }} back={() => setResult(undefined)} />
  </>;
  if (result) return <><Results result={result} openCare={openCare} />
    {detailStatus && <p className="muted" role="status">{detailStatus}</p>}
    {result.outcome === "suggestions" && !!result.followUpQuestions?.length && !report && <section className="panel stack">
      <h2>Refine the possibilities</h2>
      <form className="stack" onSubmit={event => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        const additions = result.followUpQuestions?.flatMap((question, index) => {
          const answer = data.get(String(index));
          const feature = question.replace(/^Do you also have /, "").replace(/\?$/, "");
          return answer === "yes" ? [feature] : answer === "no" ? ["No " + feature] : [];
        }) ?? [];
        setSymptoms(current => current + ". " + additions.join(". "));
        setResult(undefined);
      }}>
        {result.followUpQuestions.map((question,index) => <label key={question}>{question}<select name={String(index)} defaultValue="skip">
          <option value="skip">Skip / unsure</option><option value="yes">Yes</option><option value="no">No</option></select></label>)}
        <button className="button secondary">Review updated symptoms</button>
      </form>
    </section>}
    {error && <><Status message={error} /><button className="button secondary" onClick={() => { setError(""); setResult({...result}); }}>Retry result check</button></>}
    {result.outcome !== "pending" && <div className="button-row spaced">
      {result.outcome === "insufficient" && !report && <button className="button secondary" type="button"
        onClick={() => { setResult(undefined); setError(""); }}>Edit symptom description</button>}
      <button className="button secondary" onClick={reset}><RotateCcw size={17} />Start a new assessment</button>
    </div>}</>;

  const steps = sessionLoading ? <Loading>Checking your session…</Loading> : !user ?
      <section className="panel"><Empty icon={<LockKeyhole size={26} />} title="Sign in to start">
        <p>Sign in to continue. This form sends your text or file only when you submit it.</p><button className="button primary" onClick={signIn}>Sign in</button>
      </Empty></section> : safety?.outcome !== "continue" ?
      <section className="panel intake-width">
        <div className="section-heading"><div><h2>Check for urgent symptoms</h2><p>Are any of these happening right now?</p></div><ShieldCheck size={25} /></div>
        {safety?.outcome === "clarify" && <Status message={safety.message} />}
        <form onSubmit={screen} className="stack">
          {prompts.map(([key, label]) => <fieldset className="safety-row" key={key}><legend>{label}</legend>
            <div className="segmented">{(["yes", "no", "unsure"] as Answer[]).map((choice) => <label key={choice} className={answers[key] === choice ? "selected" : ""}>
              <input type="radio" name={key} value={choice} checked={answers[key] === choice} required
                onChange={() => { setAnswers({ ...answers, [key]: choice }); if (safety?.outcome === "clarify") setSafety(undefined); }} />
              {choice === "unsure" ? "Not sure" : choice === "yes" ? "Yes" : "No"}</label>)}</div>
          </fieldset>)}
          <div className="button-row"><button className="button primary" disabled={busy}>{busy ? "Checking…" : "Continue"}</button>
            <button className="button secondary" type="button" disabled={busy} onClick={() => setAnswers({chestPain: "no", strokeSigns: "no", severeBleeding: "no", selfHarm: "no"})}>None of these</button></div>
        </form>
      </section> : !notice ? (error ? <button className="button secondary" onClick={() => { setRevision(revision + 1); setError(""); }}>Retry privacy choices</button> : <Loading>Loading privacy choices…</Loading>) :
      !hasConsent("intake_processing") ? <section className="panel"><h2>Review your privacy choices</h2>
        <form className="stack" onSubmit={consent}>
          <label className="checkbox"><input type="checkbox" required checked={agree} onChange={(event) => setAgree(event.target.checked)} />
            <span>Allow MediMatch to process this assessment. Process-only records expire within 24 hours.</span></label>
          <label className="checkbox"><input type="checkbox" checked={save} onChange={(event) => setSave(event.target.checked)} />
            <span>Save reports and assessments in my history (optional).</span></label>
          <button className="button primary" disabled={busy || !agree}>{busy ? "Saving choices…" : "Continue"}</button>
        </form></section> : null;

  return <>
    <PageHeading title="New assessment">Share a report or describe what you’re experiencing.</PageHeading>
    {error && <Status message={error} />}
    <div className="stack intake-width">
        {!report && <div className="view-switch" aria-label="Input type">
          <button type="button" aria-pressed={selectedMode === "report"} onClick={() => { setSelectedMode("report"); setError(""); }}><FileText size={17} />Upload report</button>
          <button type="button" aria-pressed={selectedMode === "symptoms"} onClick={() => { setSelectedMode("symptoms"); setError(""); }}><MessageSquareText size={17} />Describe symptoms</button>
        </div>}
        {selectedMode === "symptoms" && !report ? <section className="panel"><h2>Describe your symptoms</h2>
          {syntheticOnly && <p className="muted">Use made-up symptoms in this demo. Try the sample to see how possible causes are explained.</p>}
          <form className="stack" onSubmit={assess}>
            <label>{voice ? "Review and edit your transcript" : "What are you experiencing?"}
              <textarea rows={6} required maxLength={6000} value={symptoms} onChange={(event) => setSymptoms(event.target.value)}
                placeholder="Describe what you feel, when it started and how it has changed." /></label>
            <div className="button-row" aria-label="Symptom suggestions">{symptomChoices.slice(0,6).map(choice =>
              <button key={choice} type="button" className="button secondary" onClick={() => setSymptoms(current =>
                current.trim() ? current.replace(/[^,.;\n]*$/, "") + " " + (symptomLabels[choice] ?? choice) + ", " :
                (symptomLabels[choice] ?? choice) + ", ")}>{symptomLabels[choice] ?? choice}</button>)}</div>
            <details><summary>Age and symptom timing (optional)</summary><div className="form-grid">
              <label>Age in years<input type="number" min={0} max={120} value={age} onChange={e => setAge(e.target.value)} /></label>
              <label>Sex at birth<select value={sex} onChange={e => setSex(e.target.value as typeof sex)}>
                <option value="unspecified">Prefer not to say</option><option value="female">Female</option><option value="male">Male</option></select></label>
              <label>How long has this lasted?<select value={duration} onChange={e => setDuration(e.target.value as typeof duration)}>
                <option value="unknown">Unsure</option><option value="under_2_days">Under two days</option><option value="2_to_14_days">Two days to two weeks</option>
                <option value="over_2_weeks">Over two weeks</option></select></label>
            </div></details>
            {syntheticOnly && <div className="button-row"><button type="button" className="button secondary" disabled={busy}
              onClick={() => { setSymptoms(mildExample); setVoice(false); setError(""); }}>Try a mild symptom example</button></div>}
            {canSubmit && safety?.outcome === "continue" && (hasConsent("external_processing")
              ? <Voice receipt={safety.screenToken} setTranscript={(text) => { setSymptoms(text); setVoice(true); }} />
              : <p className="muted">Voice transcription can be enabled under Settings & privacy.</p>)}
            {hasConsent("external_processing") && <label><input type="checkbox" checked={externalExtraction}
              onChange={e=>setExternalExtraction(e.target.checked)} />Allow sending this symptom description to the configured language model for this assessment</label>}
            {!canSubmit && <p className="muted">Complete the steps below to submit your symptoms.</p>}
            <button className="button primary" disabled={!canSubmit || busy || !symptoms.trim()}><FileHeart size={17} />
              {busy ? "Checking…" : voice ? "Confirm transcript and assess" : "Get assessment"}</button>
          </form></section> : !report ? <section className="panel">
          <h2>Upload a medical report</h2>
          <form className="stack" onSubmit={upload}>
            <label>Report type<select value={kind} onChange={(event) => setKind(event.target.value as Model<"ReportKind">)}>
              {Object.entries(kinds).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
            <label className={`dropzone ${dragging ? "dragging" : ""}`}
              onDragOver={(event) => { event.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)}
              onDrop={(event) => {
                event.preventDefault(); setDragging(false);
                if (!event.dataTransfer.files.length) return;
                if (input.current) input.current.value = "";
                chooseFile(event.dataTransfer.files[0]);
              }}>
              <span className="icon-tile" aria-hidden>{file ? <Check size={24} /> : <UploadCloud size={24} />}</span>
              <strong id="report-file-label">Report file</strong>
              <input ref={input} className="report-file" type="file" accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
                aria-labelledby="report-file-label" aria-describedby="report-file-types" onChange={(event) => chooseFile(event.target.files?.[0])} />
              <span id="report-file-types">Drop a PDF, JPG, or PNG here, up to 15 MB.</span>
              {file && <span role="status">Selected {file.name}</span>}
            </label>
            {!canSubmit && <p className="muted">Complete the steps below to upload your report.</p>}
            <button className="button primary" disabled={!canSubmit || !file || busy}><UploadCloud size={18} />{busy ? "Uploading…" : "Upload and extract"}</button>
          </form></section> : report.status === "failed" ? <section className="panel">
          <h2>Report processing failed</h2><p>Try a clear, unlocked PDF or a sharper image of the report.</p>
          <button className="button secondary" onClick={() => { setReport(undefined); setObservations(undefined); setError(""); }}>Upload another file</button>
        </section> : !readyForReview(report) ? <section className="panel"><Loading>Extracting findings from your report…</Loading>
          <p className="muted">Most reports are ready within two minutes. Keep this page open while we read the file securely.</p>
          <p className="processing-time" role="status">Processing time: {processingSeconds < 60 ? `${processingSeconds} seconds` : `${Math.floor(processingSeconds / 60)} min ${processingSeconds % 60} sec`}</p>
          {processingSeconds >= 120 && <Status tone="info" message="This report is taking longer than usual, but processing is still active. Clear, shorter reports are faster to read." />}
          <div className="button-row spaced">
            <button className="button secondary" onClick={() => { setReport({...report}); setError(""); }}>Check status now</button>
            <button className="button secondary" onClick={() => { setReport(undefined); setObservations(undefined); setError(""); }}>Upload a different report</button>
          </div>
        </section> : observations ? <>
          <section className="panel"><h2>Review extracted findings</h2><p>Compare the values and units with your original report.</p>
            <a className="text-button" href={`/api/v1/reports/${report.id}/original`}>Download original report</a>
            {report.status === "ready" && !editingFindings ? <>
              <div className="simple-list">{observations.items.map((item) => <div key={item.id}><strong>{item.testName}</strong><span>{item.rawValue} {item.rawUnit} · {item.confirmation}</span></div>)}</div>
              <div className="button-row spaced"><button className="button primary" type="button" disabled={busy} onClick={() => assess()}>{busy ? "Checking…" : "Get assessment"}</button>
                {!!observations.items.length && <button className="button secondary" type="button" disabled={busy} onClick={() => setEditingFindings(true)}>Edit findings</button>}</div>
            </> : <form className="stack" key={observations.revision} onSubmit={review}>
              {!observations.items.length && <Status tone="info" message="The report did not contain values MediMatch could extract." />}
              {observations.items.map((item) => {
                const draft = drafts[item.id];
                if (!draft) return null;
                const update = (values: Partial<Draft["values"]>) => setDrafts((old) => ({...old, [item.id]: {...draft, values: {...draft.values, ...values}}}));
                return <div className="observation" key={item.id}>
                  <div className="section-heading"><div><strong>{item.testName}</strong>
                    <p>{item.rawValue} {item.rawUnit}{item.referenceText && ` · Ref. ${item.referenceText}`} · Page {item.sourcePage}</p></div>
                    <label><span className="sr-only">Review action for {item.testName}</span><select required value={draft.action}
                      onChange={(event) => setDrafts({...drafts, [item.id]: {...draft, action: event.target.value as Draft["action"]}})}>
                      <option value="">Choose action</option><option value="confirm">Confirm</option><option value="correct">Correct</option><option value="reject">Exclude</option>
                    </select></label></div>
                  {draft.action === "correct" && <div className="form-grid">
                    <label>Test name<input required maxLength={160} value={draft.values.testName} onChange={(event) => update({testName: event.target.value})} /></label>
                    <label>Value<input required maxLength={160} value={draft.values.rawValue} onChange={(event) => update({rawValue: event.target.value})} /></label>
                    <label>Unit<input maxLength={160} value={draft.values.rawUnit ?? ""} onChange={(event) => update({rawUnit: event.target.value || null})} /></label>
                    <label>Reference range<input maxLength={1000} value={draft.values.referenceText ?? ""} onChange={(event) => update({referenceText: event.target.value || null})} /></label>
                    <label>Printed flag<input maxLength={160} value={draft.values.rawAbnormalFlag ?? ""} onChange={(event) => update({rawAbnormalFlag: event.target.value || null})} /></label>
                    <label>Observation date<input type="date" name={`date-${item.id}`} defaultValue={draft.values.observedOn ?? ""} /></label>
                  </div>}
                </div>;
              })}
              <button className="button primary" disabled={busy}>{busy ? "Saving…" : "Save reviewed findings"}</button>
            </form>}
          </section>
        </> : error ? <button className="button secondary" onClick={() => { setError(""); setRevision(revision + 1); }}>Retry findings</button> : <Loading>Loading findings…</Loading>}
        {steps}
      </div>
  </>;
}
