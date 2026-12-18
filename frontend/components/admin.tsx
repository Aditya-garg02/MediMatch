"use client";

import { KeyRound, Plus, Search, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, ApiError, explain, query, type Model } from "../lib/api";
import { MapPanel } from "./maps";
import { Empty, Loading, Modal, PageHeading, Status } from "./ui";

type Doctor = Model<"DoctorWrite">;
const blank: Doctor = { name: "", specialtyCodes: [], yearsExperience: null, experienceAsOf: null, gender: null,
  languages: [], profileSourceUrl: "", published: false, practices: [], credentials: [] };
const commaList = (value: string) => [...new Set(value.split(",").map((item) => item.trim()).filter(Boolean))];

export function Admin() {
  const [rows, setRows] = useState<Model<"AdminDoctorPage">>();
  const [stats, setStats] = useState<Model<"DirectoryAnalytics">>();
  const [issues, setIssues] = useState<Model<"DirectoryIssue">[]>([]);
  const [integrations, setIntegrations] = useState<Model<"ConfigStatus">>();
  const [checkingMap, setCheckingMap] = useState(false);
  const [mapResult, setMapResult] = useState<"SET" | "INVALID">();
  const [mfa, setMfa] = useState(false);
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<{data: Model<"AdminDoctor"> | null; etag: string}>();

  const load = useCallback(async () => {
    setError("");
    try {
      const [page, counts, corrections, config] = await Promise.all([
        api<Model<"AdminDoctorPage">>("/admin/doctors"), api<Model<"DirectoryAnalytics">>("/admin/analytics"),
        api<{items: Model<"DirectoryIssue">[]}>("/admin/directory-issues"),
        api<Model<"ConfigStatus">>("/health/config"),
      ]);
      setRows(page); setStats(counts); setIssues(corrections.items); setIntegrations(config); setMfa(false);
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === "admin_mfa_required") setMfa(true);
      else setError(explain(cause));
    }
  }, []);

  useEffect(() => { void load(); }, [load]);
  async function verify(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      await api("/auth/admin/mfa", {method: "POST", json: {code}});
      setCode(""); await load();
    } catch (cause) { setError(explain(cause)); } finally { setBusy(false); }
  }
  async function open(id: string) {
    setBusy(true); setError("");
    try {
      let etag = "";
      const data = await api<Model<"AdminDoctor">>(`/admin/doctors/${id}`, {onResponse: (headers) => { etag = headers.get("etag") ?? ""; }});
      setEditing({data, etag});
    } catch (cause) { setError(explain(cause)); } finally { setBusy(false); }
  }
  function updateError(cause: unknown) {
    if (cause instanceof ApiError && cause.code === "admin_mfa_required") {
      setEditing(undefined); setMfa(true);
    }
  }
  async function more() {
    if (!rows?.nextCursor) return;
    setBusy(true); setError("");
    try {
      const page = await api<Model<"AdminDoctorPage">>(query("/admin/doctors", {cursor: rows.nextCursor}));
      setRows({items: [...rows.items, ...page.items], nextCursor: page.nextCursor});
    } catch (cause) { setError(explain(cause)); } finally { setBusy(false); }
  }

  return <>
    <PageHeading title="Manage directory">Review provider credentials and monitor operational activity.</PageHeading>
    {error && <Status message={error} />}
    {mfa ? <section className="panel intake-width"><h2>Verify administrator access</h2><form className="stack" onSubmit={verify}>
      <label>Authenticator code<input inputMode="numeric" maxLength={6} pattern="[0-9]{6}" required value={code}
        onChange={(event) => setCode(event.target.value)} /></label>
      <button className="button primary" disabled={busy}><KeyRound size={17} />Verify access</button></form></section>
      : !rows ? error ? <button className="button secondary" onClick={load}>Retry directory</button> : <Loading>Loading directory administration…</Loading>
      : <div className="stack">
        {integrations && <section className="panel stack">
          <h2>Integration configuration</h2>
          <p>Google listings use Google Maps when configured. Local directory results can use OpenStreetMap without a Google key.</p>
          <dl className="form-grid">{Object.entries(integrations).map(([service, state]) =>
            <div key={service}><dt>{service}</dt><dd><strong>{state}</strong></dd></div>)}
          </dl>
          {integrations["Google Maps browser key"] === "SET" && integrations["Google Maps map ID"] === "SET" && <>
            <button className="button secondary" type="button" onClick={() => { setCheckingMap(!checkingMap); setMapResult(undefined); }}>
              {checkingMap ? "Close map check" : "Check Google Maps on this domain"}
            </button>
            {checkingMap && <><p role="status">{mapResult ?? "Checking map tiles…"}</p><MapPanel mode="google" onGoogleStatus={setMapResult} /></>}
          </>}
        </section>}
        {stats && <section className="metric-grid" aria-label="Operational totals">
          {Object.entries({ "Directory searches": stats.counts.directorySearches, "Searches with matches": stats.counts.directorySearchesWithMatches,
            "Reports processed": stats.counts.reportJobsCompleted, "Report failures": stats.counts.reportJobsFailed }).map(([label, value]) =>
            <div className="panel metric" key={label}><strong>{value.toLocaleString("en-IN")}</strong><span>{label}</span></div>)}
        </section>}
        {stats?.catalogQuality && <section className="panel stack">
          <h2>Specialist catalog quality</h2>
          <p>{stats.catalogQuality.totalCenters} sourced entries across {stats.catalogQuality.statesCovered} states and union territories.</p>
          <p>Stale center evidence: {stats.catalogQuality.staleCenters.join(", ") || "None"}</p>
          <p>Possible duplicate campuses: {stats.catalogQuality.possibleDuplicates.map((ids) => ids.join(" / ")).join(", ") || "None flagged"}</p>
          <dl className="form-grid">
            {Object.entries(stats.catalogQuality.missingFields).map(([field, count]) =>
              <div key={field}><dt>{field}</dt><dd>{count} missing</dd></div>)}
          </dl>
        </section>}
        {stats?.directoryQuality && <section className="panel stack">
          <h2>Nationwide directory quality</h2>
          <p>{stats.directoryQuality.publishedFacilities.toLocaleString("en-IN")} published facilities.</p>
          <dl className="form-grid">
            <div><dt>Phone unavailable</dt><dd>{stats.directoryQuality.missingPhone.toLocaleString("en-IN")}</dd></div>
            <div><dt>Address unavailable</dt><dd>{stats.directoryQuality.missingAddress.toLocaleString("en-IN")}</dd></div>
            <div><dt>Source older than 30 days</dt><dd>{stats.directoryQuality.staleOver30Days.toLocaleString("en-IN")}</dd></div>
            <div><dt>Specialty not documented</dt><dd>{stats.directoryQuality.missingSpecialty.toLocaleString("en-IN")}</dd></div>
            <div><dt>Community-only specialty tag</dt><dd>{stats.directoryQuality.communityOnlySpecialty.toLocaleString("en-IN")}</dd></div>
            <div><dt>Possible duplicate facilities</dt><dd>{stats.directoryQuality.possibleDuplicates.toLocaleString("en-IN")}</dd></div>
          </dl>
        </section>}
        <section className="panel stack">
          <h2>Reported directory corrections</h2>
          {issues.length ? <div className="simple-list">{issues.map((issue) => <div key={issue.id}>
            <span><strong>{issue.comment}</strong><small>{issue.status} · {new Date(issue.createdAt).toLocaleDateString("en-IN")}</small></span>
            {issue.status === "open" && <div className="button-row">
              {(["resolved", "dismissed"] as const).map((status) =>
                <button type="button" className="button secondary" key={status} onClick={async () => {
                  setError("");
                  try {
                    await api(`/admin/directory-issues/${issue.id}`, {method: "POST", json: {status}});
                    setIssues((old) => old.map((item) => item.id === issue.id ? {...item, status} : item));
                  } catch (cause) { setError(explain(cause)); }
                }}>{status === "resolved" ? "Mark resolved" : "Dismiss"}</button>)}
            </div>}
          </div>)}</div> : <p className="muted">No corrections have been reported.</p>}
        </section>
        <section className="panel"><div className="section-heading"><h2>Doctor profiles</h2>
          <button className="button primary" onClick={() => setEditing({data: null, etag: ""})}><Plus size={17} />New doctor</button></div>
          {rows.items.length ? <div className="simple-list">{rows.items.map((row) => <div key={row.id}>
            <span><strong>{row.profile.name}</strong><small>{row.profile.published ? "Published" : "Draft"}</small></span>
            <button className="button secondary" disabled={busy} onClick={() => open(row.id)}>Edit profile</button>
          </div>)}</div> : <Empty icon={<ShieldCheck size={25} />} title="No doctor profiles"><p>Create a draft to begin credential review.</p></Empty>}
          {rows.nextCursor && <button className="button secondary" disabled={busy} onClick={more}>Load more</button>}
        </section>
      </div>}
    {editing && <DoctorEditor original={editing.data} initialTag={editing.etag} close={() => setEditing(undefined)}
      updateError={updateError} saved={() => { setEditing(undefined); void load(); }} />}
  </>;
}

function toDraft(data: Model<"AdminDoctor"> | null): Doctor {
  if (!data) return blank;
  return { ...data.profile, credentials: data.profile.credentials.map(({council, registrationNumber, qualifications, sourceUrl}) =>
    ({council, registrationNumber, qualifications, sourceUrl})) };
}

function DoctorEditor({ original, initialTag, close, updateError, saved }: {
  original: Model<"AdminDoctor"> | null; initialTag: string; close: () => void; updateError: (error: unknown) => void; saved: () => void;
}) {
  const [data, setData] = useState(toDraft(original));
  const [stored, setStored] = useState(original);
  const [etag, setTag] = useState(initialTag);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState(false);
  const [facilityTerm, setFacilityTerm] = useState("");
  const [options, setOptions] = useState<Model<"FacilityOption">[]>([]);
  const [specialties, setSpecialties] = useState<Model<"Specialty">[]>([]);
  const [review, setReview] = useState<Model<"ConfirmCredential">>();

  useEffect(() => { void api<Model<"Specialty">[]>("/directory/specialties").then(setSpecialties, () => {}); }, []);

  async function run(action: () => Promise<void>) {
    setBusy(true); setError(""); setInfo("");
    try { await action(); } catch (cause) { setError(explain(cause)); updateError(cause); }
    finally { setBusy(false); }
  }
  const captureTag = (headers: Headers) => { const next = headers.get("etag"); if (next) setTag(next); };
  function save(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      await api<Model<"AdminDoctor">>(stored ? `/admin/doctors/${stored.id}` : "/admin/doctors", {
        method: stored ? "PUT" : "POST", json: data,
        headers: stored ? {"If-Match": etag} : undefined, key: stored ? undefined : crypto.randomUUID(),
      });
      saved();
    });
  }
  function updatePractice(index: number, next: Partial<Doctor["practices"][number]>) {
    setData({...data, practices: data.practices.map((item, i) => i === index ? {...item, ...next} : item)});
  }
  function updateCredential(index: number, next: Partial<Doctor["credentials"][number]>) {
    setData({...data, credentials: data.credentials.map((item, i) => i === index ? {...item, ...next} : item)});
  }

  return <Modal title={stored ? "Edit doctor profile" : "New doctor profile"} close={close}>
    {error && <Status message={error} />}{info && <Status tone="info" message={info} />}
    <form className="stack" onSubmit={save}>
      <div className="form-grid">
        <label>Doctor name<input value={data.name} required maxLength={160} onChange={(event) => setData({...data, name: event.target.value})} /></label>
        <label>Profile source URL<input type="url" required value={data.profileSourceUrl} onChange={(event) => setData({...data, profileSourceUrl: event.target.value})} /></label>
        <label>Years of experience<input type="number" min={0} max={110} value={data.yearsExperience ?? ""}
          onChange={(event) => setData({...data, yearsExperience: event.target.value ? Number(event.target.value) : null})} /></label>
        <label>Experience as of<input type="date" value={data.experienceAsOf ?? ""} onChange={(event) => setData({...data, experienceAsOf: event.target.value || null})} /></label>
        <label>Gender<input value={data.gender ?? ""} onChange={(event) => setData({...data, gender: event.target.value || null})} maxLength={160} /></label>
        <label>Languages, separated by commas<input defaultValue={data.languages.join(", ")} onChange={(event) => setData({...data, languages: commaList(event.target.value)})} /></label>
      </div>
      <fieldset className="admin-specialties"><legend>Specialties</legend>{specialties.map(({code, name}) =>
        <label className="checkbox" key={code}><input type="checkbox" checked={data.specialtyCodes.includes(code)}
          onChange={(event) => setData({...data, specialtyCodes: event.target.checked ? [...data.specialtyCodes, code] : data.specialtyCodes.filter((item) => item !== code)})} />{name}</label>)}</fieldset>
      <h3>Practices</h3>
      <div className="inline-form"><label className="grow">Facility name<input value={facilityTerm} onChange={(event) => setFacilityTerm(event.target.value)} /></label>
        <button className="button secondary" type="button" disabled={busy || facilityTerm.trim().length < 2} onClick={() => run(async () => {
          const reply = await api<Model<"FacilityOptions">>(query("/admin/facilities", {q: facilityTerm.trim()}));
          setOptions(reply.items);
          if (!reply.items.length) setInfo("No stored facilities matched that name.");
        })}><Search size={16} />Find facility</button></div>
      {!!options.length && <div className="choice-row">{options.map((item) => <button type="button" key={item.id} className="button secondary"
        disabled={data.practices.some((entry) => entry.facilityId === item.id)} onClick={() => setData({...data, practices: [...data.practices,
          {facilityId: item.id, phone: null, sourceUrl: "", consultationFee: null}]})}>{item.name}</button>)}</div>}
      {data.practices.map((item, index) => <div className="observation" key={item.facilityId}>
        <div className="section-heading"><strong>{options.find((option) => option.id === item.facilityId)?.name ?? `Practice ${index + 1}`}</strong>
          <button type="button" className="text-button" onClick={() => setData({...data, practices: data.practices.filter((_, i) => i !== index)})}>Remove</button></div>
        <div className="form-grid"><label>Affiliation source URL<input required type="url" value={item.sourceUrl} onChange={(event) => updatePractice(index,{sourceUrl:event.target.value})} /></label>
          <label>Phone<input value={item.phone ?? ""} onChange={(event) => updatePractice(index,{phone:event.target.value || null})} /></label>
          <label>Fee (₹)<input type="number" min={0} step={0.01} value={item.consultationFee ? item.consultationFee.minorUnits / 100 : ""}
            onChange={(event) => updatePractice(index,{consultationFee:event.target.value ? {currency:"INR",minorUnits:Math.round(Number(event.target.value)*100)} : null})} /></label></div>
      </div>)}
      <div className="section-heading"><h3>Credentials</h3><button type="button" className="button secondary" disabled={data.credentials.length >= 10}
        onClick={() => setData({...data, credentials: [...data.credentials, {council:"",registrationNumber:"",qualifications:[],sourceUrl:null}]})}><Plus size={16} />Add credential</button></div>
      {data.credentials.map((item, index) => <div className="observation" key={index}>
        <div className="form-grid">
          <label>Council<input value={item.council} required maxLength={160} onChange={(event) => updateCredential(index,{council:event.target.value})} /></label>
          <label>Registration number<input value={item.registrationNumber} required maxLength={160} onChange={(event) => updateCredential(index,{registrationNumber:event.target.value})} /></label>
          <label>Qualifications, separated by commas<input defaultValue={item.qualifications.join(", ")}
            onChange={(event) => updateCredential(index,{qualifications:commaList(event.target.value)})} /></label>
          <label>Credential source URL<input type="url" value={item.sourceUrl ?? ""} onChange={(event) => updateCredential(index,{sourceUrl:event.target.value || null})} /></label>
        </div><button type="button" className="text-button" onClick={() => setData({...data, credentials: data.credentials.filter((_, i) => i !== index)})}>Remove credential</button>
      </div>)}
      <label className="checkbox"><input type="checkbox" checked={data.published} onChange={(event) => setData({...data,published:event.target.checked})} />
        Publish after credential and practice verification</label>
      <button className="button primary" disabled={busy}>{busy ? "Saving…" : "Save doctor profile"}</button>
    </form>
    {!!stored?.profile.credentials.length && <section className="admin-review"><h3>Review saved credentials</h3>
      {stored.profile.credentials.map((item) => <div className="settings-row" key={`${item.council}-${item.registrationNumber}`}>
        <div><strong>{item.council} · {item.registrationNumber}</strong><p className="capitalize">{item.status}</p></div><button type="button" className="button secondary"
          onClick={() => setReview({council:item.council,registrationNumber:item.registrationNumber,decision:"verified",evidenceUrl:item.sourceUrl ?? ""})}>Review</button></div>)}
      {review && <form className="stack observation" onSubmit={(event) => {
        event.preventDefault();
        void run(async () => {
          const next = await api<Model<"AdminDoctor">>(`/admin/doctors/${stored.id}/credential-review`, {
            method:"POST",json:review,headers:{"If-Match":etag},onResponse:captureTag,
          });
          setStored(next); setData(toDraft(next)); setReview(undefined); setInfo("Credential review saved.");
        });
      }}><label>Decision<select value={review.decision} onChange={(event) => setReview({...review, decision:event.target.value as Model<"ConfirmCredential">["decision"]})}>
        <option value="verified">Verified</option><option value="inconclusive">Inconclusive</option><option value="rejected">Rejected</option></select></label>
        <label>Evidence URL<input required type="url" value={review.evidenceUrl} onChange={(event) => setReview({...review,evidenceUrl:event.target.value})} /></label>
        <button className="button primary" disabled={busy}>Save review</button></form>}
    </section>}
    {stored?.profile.published && <button type="button" className="button danger-outline spaced" disabled={busy} onClick={() => run(async () => {
      await api(`/admin/doctors/${stored.id}`, {method:"DELETE",headers:{"If-Match":etag}}); saved();
    })}>Unpublish profile</button>}
  </Modal>;
}
