"use client";

import { CircleHelp, Globe2, MapPin, MessageSquareText, ShieldCheck, Stethoscope } from "lucide-react";
import { useState, type FormEvent } from "react";
import { api, explain, safeLink, type Model } from "../lib/api";
import { Emergency, Loading, Modal, Status } from "./ui";

const urgency = { same_day: "Seek care today", routine: "Routine", within_24_48_hours: "See a doctor within 24–48 hours" } as const;
const educationalTopics: Record<Model<"EducationalTopic">, { label: string; description: string; source: string; url: string }> = {
  skin_rash: {
    label: "Skin rash",
    description: "Contact with an irritant or an allergen can cause a rash. Where it started and what touched the skin can help a clinician narrow down the cause.",
    source: "MedlinePlus", url: "https://medlineplus.gov/rashes.html",
  },
  urine_leakage: {
    label: "Urine leakage",
    description: "Weak pelvic floor muscles or contractions of an overactive bladder can cause leakage. A clinician will ask when it happens and whether you feel a sudden urge.",
    source: "NHS", url: "https://www.nhs.uk/conditions/urinary-incontinence/causes/",
  },
  nasal_symptoms: {
    label: "Runny or blocked nose and sneezing",
    description: "Possible causes of nasal symptoms include a cold, nasal allergies, and a sinus infection.",
    source: "MedlinePlus",
    url: "https://medlineplus.gov/ency/article/003049.htm",
  },
  sore_throat: {
    label: "Sore throat",
    description: "Viruses, irritation such as smoke, and bacterial infections can cause a sore throat.",
    source: "NHS",
    url: "https://www.nhs.uk/symptoms/sore-throat/",
  },
  cough: {
    label: "Cough",
    description: "A cough can be caused by a respiratory infection, allergies, or acid reflux, among other causes.",
    source: "NHS",
    url: "https://www.nhs.uk/symptoms/cough/",
  },
  headache: {
    label: "Headache",
    description: "Headaches have many causes, including illness, dehydration, and eyesight problems.",
    source: "NHS",
    url: "https://www.nhs.uk/symptoms/headaches/",
  },
};
export type OpenCare = (mode: "nearby" | "nationwide", code?: string) => void;

const doctorTypes: Record<string, string> = {
  "primary-care": "General physician", dermatology: "Dermatologist", urology: "Urologist",
  endocrinology: "Endocrinologist", cardiology: "Cardiologist", nephrology: "Nephrologist",
  neurology: "Neurologist", orthopaedics: "Orthopaedic specialist", paediatrics: "Paediatrician",
  ophthalmology: "Ophthalmologist", gastroenterology: "Gastroenterologist", pulmonology: "Pulmonologist",
  psychiatry: "Psychiatrist", ent: "ENT specialist", "obstetrics-gynaecology": "Obstetrician-gynaecologist",
  dentistry: "Dentist", rheumatology: "Rheumatologist", "general-surgery": "General surgeon",
  haematology: "Haematologist", neurosurgery: "Neurosurgeon", geriatrics: "Geriatrician",
  rehabilitation: "Rehabilitation medicine specialist", "infectious-diseases": "Infectious disease specialist",
  oncology: "Oncologist", "medical-oncology": "Medical oncologist", "surgical-oncology": "Surgical oncologist",
  "radiation-oncology": "Radiation oncologist", "cardiothoracic-surgery": "Cardiothoracic surgeon",
};

function doctorType(specialty: Model<"Specialty">) {
  return doctorTypes[specialty.code] ?? `Specialist in ${specialty.name.toLowerCase()}`;
}

function CareLinks({specialty, openCare}: {specialty: Model<"Specialty">; openCare: OpenCare}) {
  return <div className="button-row">
    <button className="button primary" onClick={() => openCare("nearby", specialty.code)}><MapPin size={18} />Find nearby care</button>
    <button className="button secondary" onClick={() => openCare("nationwide", specialty.code)}><Globe2 size={18} />Find specialist centers</button>
  </div>;
}

export function Results({ result, openCare, demo = false }: {result: Model<"AssessmentResult">; openCare: OpenCare; demo?: boolean}) {
  const [feedback, setFeedback] = useState(false);
  if (result.outcome === "emergency") return <Emergency action={result.action} disclaimer={result.disclaimer} />;
  if (result.outcome === "pending") return <section className="panel"><Loading>Preparing your result…</Loading></section>;
  if (result.outcome !== "suggestions") return <div className="stack">
    {result.outcome === "insufficient" && result.careNavigation && <section className="panel stack">
      <div className="result-specialty"><span className="icon-tile"><Stethoscope size={22} /></span>
        <div><span>Doctor to start with</span><h2>{doctorType(result.careNavigation.specialty)}</h2></div></div>
      <p>{result.careNavigation.reasoning}</p>
      {safeLink(result.careNavigation.sourceUrl) && <a className="text-button" href={result.careNavigation.sourceUrl} target="_blank" rel="noreferrer">About this type of care</a>}
      <CareLinks specialty={result.careNavigation.specialty} openCare={openCare} />
    </section>}
    <section className="panel"><div className="icon-tile"><CircleHelp size={24} /></div>
      <h2>{result.outcome === "unavailable" ? "Assessment unavailable"
        : result.careNavigation ? "Assessment limits" : result.reason === "unsupported_findings" ? "No personal assessment available" : "More information may be needed"}</h2>
      <p>{result.message}</p>
    </section>
    {result.outcome === "insufficient" && !!result.educationalTopics?.length && <section className="panel">
      <h2>General information about possible causes</h2>
      <p>This information describes symptoms in general. A clinician can assess your cause and urgency.</p>
      <ul className="simple-list">{result.educationalTopics.map((topic) => {
        const {label, description, source, url} = educationalTopics[topic];
        return <li key={topic}><div><strong>{label}</strong><p>{description}</p>
          <a className="text-button" href={url} target="_blank" rel="noreferrer">Read more from {source}</a></div></li>;
      })}</ul>
    </section>}
    {result.outcome === "insufficient" && !result.careNavigation && (result.reason === "missing_context" || result.reason === "unsupported_findings") &&
      <button className="button secondary" onClick={() => openCare("nearby")}><MapPin size={17} />Browse nearby care</button>}
  </div>;
  return <div className="stack">
    <section className="panel result-head">
      <div><div className="button-row">
        <span className={`pill ${result.urgency === "routine" ? "pill-teal" : "pill-warn"}`}>{urgency[result.urgency]}</span>
        {result.syntheticExample && <span className="pill">Synthetic example</span>}
      </div>
        <h2>This may be caused by {result.suggestions[0].name}</h2>
        <p>{result.suggestions[0].reasoning}</p></div>
      <div className="result-specialty"><span className="icon-tile"><Stethoscope size={22} /></span><div><span>Doctor to start with</span><strong>{doctorType(result.specialty)}</strong></div></div>
    </section>
    {result.patternDetails && <section className="panel stack"><h2>What to discuss at your visit</h2>
      <p><strong>Tests a clinician may consider</strong> {result.patternDetails.tests}.</p>
      <p><strong>Seek prompt help for</strong> {result.patternDetails.redFlags}.</p>
      {result.patternDetails.concerns.map(note=><p key={note}>{note}</p>)}<p>{result.patternDetails.advice}</p>
      <p>Match scores measure symptom overlap and require clinical review.</p></section>}
    <section className="panel"><h2>{result.patternDetails ? "Closest symptom matches" : "Possibilities to discuss"}</h2>
      <div className="result-list">{result.suggestions.map((item) => <article key={item.conditionId}>
        <span className="result-rank" aria-label={`Rank ${item.rank}`}>{item.rank}</span><div>
        <h3>{item.name}</h3><p>{item.reasoning}</p><p className="muted">{item.specialty.name}</p>
        {safeLink(item.sourceUrl) && <a className="text-button" href={item.sourceUrl} target="_blank" rel="noreferrer">Read the medical source</a>}</div>
        <span className="pill">{item.matchScore !== undefined ? `${Math.round(item.matchScore * 100)}% symptom match` : `${item.evidenceStrength} evidence`}</span></article>)}</div>
    </section>
    <section className="panel"><h2>Questions for your visit</h2><ul className="questions-list">
      {result.questions.map((question) => <li key={question}>{question}</li>)}</ul>
      {!demo && <button className="text-button" onClick={() => setFeedback(true)}><MessageSquareText size={16} />Give feedback</button>}
    </section>
    <CareLinks specialty={result.specialty} openCare={openCare} />
    {feedback && <Feedback assessmentId={result.assessmentId} close={() => setFeedback(false)} />}
  </div>;
}

function Feedback({ assessmentId, close }: {assessmentId: string; close: () => void}) {
  const [category, setCategory] = useState<Model<"FeedbackInput">["category"]>("helpful");
  const [comment, setComment] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setStatus("");
    try {
      await api("/feedback", {method: "POST", key: crypto.randomUUID(), json: {
        assessmentId, category, ...(comment.trim() ? {comment: comment.trim()} : {}),
      }});
      setSent(true);
    } catch (error) { setStatus(explain(error)); } finally { setBusy(false); }
  }
  return <Modal title="Assessment feedback" close={close}>{sent ? <Status tone="info" message="Feedback received. Thank you." /> :
    <form className="stack" onSubmit={submit}>{status && <Status message={status} />}
      <label>Type of feedback<select value={category} onChange={(event) => setCategory(event.target.value as Model<"FeedbackInput">["category"])}>
        <option value="helpful">Helpful</option><option value="incorrect_extraction">Incorrect extraction</option>
        <option value="safety">Safety concern</option><option value="other">Other</option></select></label>
      <label>Comment (optional)<textarea rows={3} value={comment} maxLength={1000} onChange={(event) => setComment(event.target.value)} /></label>
      <button className="button primary" disabled={busy}>{busy ? "Sending…" : "Send feedback"}</button>
    </form>}
  </Modal>;
}
