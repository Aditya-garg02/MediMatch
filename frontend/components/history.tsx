"use client";

import { ChartNoAxesCombined, History as HistoryIcon, FileText, LockKeyhole, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, apiRoot, ApiError, dateLabel, explain, query, type Model } from "../lib/api";
import { Results, type OpenCare } from "./results";
import { Empty, Loading, Modal, PageHeading, Status } from "./ui";

export function History({ user, signIn, start, privacy, openCare }: {
  user: Model<"User"> | null; signIn: () => void; start: (mode: "report") => void; privacy: () => void; openCare: OpenCare;
}) {
  const [reports, setReports] = useState<Model<"ReportHistory">>();
  const [assessments, setAssessments] = useState<Model<"AssessmentHistory">>();
  const [series, setSeries] = useState<Model<"TrendSeries">[]>([]);
  const [active, setActive] = useState<"reports" | "assessments" | "trends">("reports");
  const [selected, setSelected] = useState(0);
  const [detail, setDetail] = useState<Model<"Report">>();
  const [result, setResult] = useState<Model<"AssessmentResult">>();
  const [erase, setErase] = useState<{type: "reports" | "assessments"; id: string}>();
  const [error, setError] = useState("");
  const [blocked, setBlocked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [load, setLoad] = useState(0);
  useEffect(() => {
    if (!user) return;
    const controller = new AbortController();
    Promise.all([
      api<Model<"ReportHistory">>("/reports", {signal: controller.signal}),
      api<Model<"AssessmentHistory">>("/assessments", {signal: controller.signal}),
      api<Model<"TrendResponse">>("/me/trends", {signal: controller.signal}),
    ]).then(([documents, results, trends]) => {
      setReports(documents); setAssessments(results); setSeries(trends.series); setBlocked(false); setSelected(0);
    }).catch((cause) => {
      if (controller.signal.aborted) return;
      if (cause instanceof ApiError && cause.code === "consent_required") setBlocked(true);
      else setError(explain(cause));
    });
    return () => controller.abort();
  }, [user, load]);

  async function more() {
    setBusy(true); setError("");
    try {
      if (active === "reports" && reports?.nextCursor) {
        const page = await api<Model<"ReportHistory">>(query("/reports", {cursor: reports.nextCursor}));
        setReports({items: [...reports.items, ...page.items], nextCursor: page.nextCursor});
      } else if (active === "assessments" && assessments?.nextCursor) {
        const page = await api<Model<"AssessmentHistory">>(query("/assessments", {cursor: assessments.nextCursor}));
        setAssessments({items: [...assessments.items, ...page.items], nextCursor: page.nextCursor});
      }
    } catch (cause) { setError(explain(cause)); } finally { setBusy(false); }
  }

  async function remove() {
    if (!erase) return;
    setBusy(true); setError("");
    try {
      await api(`/${erase.type}/${erase.id}`, {method: "DELETE"});
      setReports(undefined); setAssessments(undefined); setLoad(load + 1);
      setErase(undefined); setDetail(undefined); setResult(undefined);
    } catch (cause) { setError(explain(cause)); setErase(undefined); }
    finally { setBusy(false); }
  }

  return <>
    <PageHeading title="Report history">Review saved reports, previous assessments and lab trends.</PageHeading>
    {error && <Status message={error} />}
    {!user || blocked ? <section className="panel"><Empty icon={<LockKeyhole size={24} />} title={blocked ? "History is turned off" : "Sign in to see your history"}>
      <p>{blocked ? "Enable history to save future reports and assessments." : "Your reports and trends are private to your account."}</p>
      <button className="button primary" onClick={blocked ? privacy : signIn}>{blocked ? "Manage privacy settings" : "Sign in"}</button>
    </Empty></section> : !reports || !assessments ? error ?
      <button className="button secondary" onClick={() => { setError(""); setLoad(load + 1); }}>Retry history</button> : <Loading>Loading history…</Loading>
      : <div className="stack">
        <div className="view-switch" aria-label="History sections">
          <button aria-pressed={active === "reports"} onClick={() => setActive("reports")}><FileText size={17} />Reports</button>
          <button aria-pressed={active === "assessments"} onClick={() => setActive("assessments")}><HistoryIcon size={17} />Assessments</button>
          <button aria-pressed={active === "trends"} onClick={() => setActive("trends")}><ChartNoAxesCombined size={17} />Lab trends</button>
        </div>
        {active === "reports" && <section className="panel"><h2>Saved reports</h2>
          {reports.items.length ? <div className="simple-list">{reports.items.map((item) => <div key={item.id}>
            <span><strong className="capitalize">{item.kind.replaceAll("_", " ")}</strong><small>{dateLabel(item.createdAt)} · {item.status.replaceAll("_", " ")}</small></span>
            <div className="button-row"><button className="button secondary" onClick={() => setDetail(item)}>View</button>
              <button className="icon-button" aria-label={`Delete report from ${dateLabel(item.createdAt)}`} onClick={() => setErase({type: "reports", id: item.id})}><Trash2 size={17} /></button></div>
          </div>)}</div> : <Empty icon={<FileText size={25} />} title="No saved reports"><button className="button primary" onClick={() => start("report")}>Upload a report</button></Empty>}
          {reports.nextCursor && <button className="button secondary" disabled={busy} onClick={more}>Load more</button>}
        </section>}
        {active === "assessments" && <section className="panel"><h2>Saved assessments</h2>
          {assessments.items.length ? <div className="simple-list">{assessments.items.map((item) => <div key={item.assessmentId}>
            <span><strong>{item.outcome === "suggestions" ? item.specialty.name : "Assessment"}</strong><small className="capitalize">{item.outcome}</small></span>
            <div className="button-row"><button className="button secondary" onClick={() => setResult(item)}>View result</button>
              <button className="icon-button" aria-label="Delete assessment" onClick={() => setErase({type: "assessments", id: item.assessmentId})}><Trash2 size={17} /></button></div>
          </div>)}</div> : <Empty icon={<HistoryIcon size={24} />} title="No saved assessments"><p>Completed assessments will appear here when saving is enabled.</p></Empty>}
          {assessments.nextCursor && <button className="button secondary" disabled={busy} onClick={more}>Load more</button>}
        </section>}
        {active === "trends" && <section className="panel"><div className="section-heading"><div><h2>Lab trends</h2><p>Confirmed values with comparable units and known dates.</p></div>
          {series.length > 0 && <label><span className="sr-only">Lab measurement</span><select value={selected} onChange={(event) => setSelected(Number(event.target.value))}>
            {series.map((line, index) => <option key={index} value={index}>{testTitle(line.testCode)} ({line.unit}){line.specimenCode ? ` · ${line.specimenCode}` : ""}</option>)}</select></label>}</div>
          {series[selected] ? <TrendChart line={series[selected]} /> : <Empty icon={<ChartNoAxesCombined size={25} />} title="No comparable lab values">
            <p>Confirm an observation and add its date during report review to see it here.</p></Empty>}
        </section>}
      </div>}
    {detail && <ReportDetail item={detail} close={() => setDetail(undefined)} />}
    {result && <Modal title="Saved assessment" close={() => setResult(undefined)}><Results result={result} openCare={(mode, code) => { setResult(undefined); openCare(mode, code); }} /></Modal>}
    {erase && <Modal title={erase.type === "reports" ? "Delete this report?" : "Delete this assessment?"} close={() => !busy && setErase(undefined)}>
      <p>{erase.type === "reports" ? "This removes the report, its observations and linked assessments." : "This removes the saved assessment from your account."}</p>
      <div className="button-row"><button className="button secondary" disabled={busy} onClick={() => setErase(undefined)}>Cancel</button>
        <button className="button danger-button" disabled={busy} onClick={remove}>{busy ? "Deleting…" : "Delete"}</button></div>
    </Modal>}
  </>;
}

function ReportDetail({ item, close }: {item: Model<"Report">; close: () => void}) {
  const [rows, setRows] = useState<Model<"Observation">[]>();
  const [error, setError] = useState("");
  const ready = item.status === "ready" || item.status === "needs_review";
  useEffect(() => {
    if (!ready) return;
    const controller = new AbortController();
    api<Model<"ObservationList">>(`/reports/${item.id}/observations`, {signal: controller.signal}).then(({items}) => setRows(items))
      .catch((cause) => { if (!controller.signal.aborted) setError(explain(cause)); });
    return () => controller.abort();
  }, [item.id, ready]);
  return <Modal title="Report details" close={close}><p className="muted">{dateLabel(item.createdAt)} · {item.status.replaceAll("_", " ")}</p>
    {ready && <a className="button secondary" href={`${apiRoot}/reports/${item.id}/original`}>Download original</a>}
    {error && <Status message={error} />}
    {ready && !rows && !error && <Loading>Loading findings…</Loading>}
    {rows && (rows.length ? <div className="simple-list">{rows.map((row) => <div key={row.id}>
      <span><strong>{row.testName}</strong><small>{row.confirmation} · Page {row.sourcePage}</small></span><span>{row.rawValue} {row.rawUnit}</span>
    </div>)}</div> : <Status tone="info" message="There are no extracted observations for this report." />)}
  </Modal>;
}

function testTitle(code: string) {
  return code === "hba1c" ? "HbA1c" : code.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
}

function TrendChart({ line }: {line: Model<"TrendSeries">}) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const points = line.points.map(({date, value}) => ({x: Date.parse(date), y: Number(value)}))
      .filter((point) => Number.isFinite(point.x) && Number.isFinite(point.y));
    function draw() {
      if (!canvas || !points.length) return;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      const dpr = window.devicePixelRatio || 1;
      canvas.width = width * dpr; canvas.height = height * dpr; ctx.scale(dpr, dpr);
      const pad = {top: 18, right: 17, bottom: 36, left: 54};
      const min = Math.min(...points.map((point) => point.y));
      const max = Math.max(...points.map((point) => point.y));
      const delta = max - min || Math.max(Math.abs(min) * .08, 1);
      const start = points[0].x, end = points[points.length - 1].x;
      const x = (value: number) => end === start ? width / 2 : pad.left + (value - start) / (end - start) * (width - pad.left - pad.right);
      const y = (value: number) => height - pad.bottom - (value - min + .1 * delta) / (1.2 * delta) * (height - pad.top - pad.bottom);
      ctx.font = '12px "Inter Variable", sans-serif'; ctx.fillStyle = "#506660"; ctx.textAlign = "right";
      for (let tick = 0; tick <= 4; tick += 1) {
        const value = min + tick / 4 * delta;
        ctx.fillText(value.toLocaleString("en-IN", {maximumFractionDigits: 2}), pad.left - 8, y(value) + 4);
        ctx.strokeStyle = "#dce8e3"; ctx.beginPath(); ctx.moveTo(pad.left, y(value)); ctx.lineTo(width - pad.right, y(value)); ctx.stroke();
      }
      ctx.strokeStyle = "#127369"; ctx.lineWidth = 2; ctx.beginPath();
      points.forEach((point, index) => index ? ctx.lineTo(x(point.x), y(point.y)) : ctx.moveTo(x(point.x), y(point.y))); ctx.stroke();
      ctx.fillStyle = "#127369";
      for (const point of points) { ctx.beginPath(); ctx.arc(x(point.x), y(point.y), 4, 0, Math.PI * 2); ctx.fill(); }
      ctx.fillStyle = "#506660"; ctx.textAlign = "left"; ctx.fillText(dateLabel(new Date(start).toISOString()), pad.left, height - 11);
      if (end !== start && width >= 290) { ctx.textAlign = "right"; ctx.fillText(dateLabel(new Date(end).toISOString()), width - pad.right, height - 11); }
    }
    draw(); const resize = new ResizeObserver(draw); resize.observe(canvas);
    return () => resize.disconnect();
  }, [line]);
  return <div className="trend"><h3>{testTitle(line.testCode)} <small>({line.unit})</small></h3>
    <canvas className="trend-canvas" ref={ref} role="img" aria-label={`${testTitle(line.testCode)} trend in ${line.unit} by observation date`} />
    <details><summary>View values by date</summary><table><thead><tr><th>Date</th><th>{testTitle(line.testCode)} ({line.unit})</th></tr></thead>
      <tbody>{line.points.map((point) => <tr key={point.observationId}><td>{dateLabel(point.date)}</td><td>{point.value}</td></tr>)}</tbody></table></details>
  </div>;
}
