"use client";

import dynamic from "next/dynamic";
import { Building2, ExternalLink, Globe2, LocateFixed, Map, MapPin, Search, SlidersHorizontal, Star, Stethoscope } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, dateLabel, explain, query, safeLink, type Model } from "../lib/api";
import { Empty, Loading, Modal, PageHeading, Status } from "./ui";

const ProviderMap = dynamic(() => import("./maps").then((module) => module.MapPanel), {
  ssr: false, loading: () => <Loading>Loading map…</Loading>,
});
type Mode = "nearby" | "nationwide";
type Listing = Model<"Listing">;
type Filters = Model<"DirectoryFilters">;
type SearchForm = Model<"DirectoryQuery">;
type NationalSelection = {need?: string; specialtyCode?: string};
const indiaPin = /^[1-9][0-9]{5}$/;

function localityQuery(input: string) {
  const value = input.trim().replace(/\s+/g, " ");
  return /^[1-9][0-9]{2} [0-9]{3}$/.test(value) ? value.replace(" ", "") : value;
}

export function Directory({ mode, initialSpecialty, switchMode }: {
  mode: Mode; initialSpecialty?: string; switchMode: (mode: Mode) => void;
}) {
  return <>
    <PageHeading title={mode === "nearby" ? "Find nearby care" : "Specialist centers across India"}>
      {mode === "nearby" ? "Find doctors, hospitals and clinics within your chosen radius." : "Find care by specialty or care need, with source evidence for each listing."}
    </PageHeading>
    <div className="view-switch" aria-label="Search type">
      <button aria-pressed={mode === "nearby"} onClick={() => switchMode("nearby")}><MapPin size={17} />Nearby care</button>
      <button aria-pressed={mode === "nationwide"} onClick={() => switchMode("nationwide")}><Globe2 size={17} />Across India</button>
    </div>
    {mode === "nearby" ? <Nearby initialSpecialty={initialSpecialty} openNationwide={() => switchMode("nationwide")} /> : <Nationwide initialSpecialty={initialSpecialty} />}
  </>;
}

function Nearby({ initialSpecialty, openNationwide }: {initialSpecialty?: string; openNationwide: () => void}) {
  const [area, setArea] = useState("");
  const [localities, setLocalities] = useState<Model<"Locality">[]>([]);
  const [center, setCenter] = useState<Model<"SearchCenter">>();
  const [centerLabel, setCenterLabel] = useState("");
  const [radius, setRadius] = useState(10);
  const [kind, setKind] = useState<NonNullable<SearchForm["listingType"]>>("all");
  const [sort, setSort] = useState<NonNullable<SearchForm["sort"]>>("recommended");
  const [filters, setFilters] = useState<Filters>(initialSpecialty ? {specialtyCode: initialSpecialty} : {});
  const [specialties, setSpecialties] = useState<Model<"Specialty">[]>([]);
  const [expanded, setExpanded] = useState(!!initialSpecialty);
  const [picking, setPicking] = useState(false);
  const [tab, setTab] = useState<"list" | "map">("list");
  const [page, setPage] = useState<Model<"DirectoryPage">>();
  const [lastQuery, setLastQuery] = useState<SearchForm>();
  const [items, setItems] = useState<Listing[]>([]);
  const [detail, setDetail] = useState<Listing>();
  const [lookupMessage, setLookupMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<"area" | "search" | "location">();
  const request = useRef<AbortController>(null);
  const lookupTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const choices = useRef<HTMLUListElement>(null);
  const term = localityQuery(area);

  useEffect(() => {
    const controller = new AbortController();
    api<Model<"Specialty">[]>("/directory/specialties", {signal: controller.signal}).then(setSpecialties, () => {});
    return () => { controller.abort(); cancelLookup(); };
  }, []);

  function cancelLookup() {
    clearTimeout(lookupTimer.current);
    request.current?.abort();
  }

  function requestSignal() {
    cancelLookup();
    request.current = new AbortController();
    return request.current.signal;
  }

  function clearResults() {
    setPage(undefined); setLastQuery(undefined); setItems([]);
  }

  function editArea(value: string) {
    cancelLookup();
    setBusy(undefined); setArea(value); setCenter(undefined); setCenterLabel("");
    setLocalities([]); setLookupMessage(""); setError(""); clearResults();
    const input = localityQuery(value);
    const shouldSuggest = /^[0-9 ]+$/.test(input) ? indiaPin.test(input) : input.length >= 3;
    if (shouldSuggest) lookupTimer.current = setTimeout(() => { void findArea(input, false); }, 400);
  }

  async function findArea(term: string, submitted: boolean) {
    if (term.length < 2) return;
    const isPin = indiaPin.test(term);
    setLookupMessage(""); setError(""); setLocalities([]);
    if (/^[0-9 ]+$/.test(term) && !isPin) {
      setError("Enter a six-digit Indian PIN code.");
      return;
    }
    if (submitted) setBusy("area");
    const signal = requestSignal();
    try {
      const {items: matches} = await api<Model<"LocalityList">>(query("/directory/localities", {q: term}), {signal});
      if (signal.aborted) return;
      if (submitted && matches.length === 1) {
        selectLocality(matches[0]);
        return;
      }
      setLocalities(matches);
      if (!matches.length) setLookupMessage(isPin
        ? `PIN ${term} is missing from the directory. Search by area name, use your location, or drop a pin.`
        : "No matching locality. Try another spelling, use your location, or drop a pin.");
      else if (isPin && matches.length > 1) setLookupMessage(`PIN ${term} matches several areas. Choose your locality to search nearby.`);
      else setLookupMessage("Choose your locality to search nearby.");
      if (submitted && matches.length) requestAnimationFrame(() => {
        if (!signal.aborted) choices.current?.querySelector("button")?.focus();
      });
    } catch (cause) { if (!signal.aborted) setError(explain(cause)); }
    finally { if (!signal.aborted) setBusy(undefined); }
  }

  function choose(point: Model<"SearchCenter">, name: string) {
    cancelLookup();
    setBusy(undefined); setCenter(point); setCenterLabel(name);
    setLocalities([]); setLookupMessage(""); setError(""); clearResults();
  }

  function selectLocality(item: Model<"Locality">) {
    const point = {kind: "locality", lookupId: item.lookupId} as const;
    const name = `${item.label}, ${item.stateOrUnionTerritory}`;
    choose(point, item.pinCode ? `PIN ${item.pinCode} · ${name}` : name);
    setPicking(false);
    void search({center: point, radiusKm: radius, listingType: kind, sort, filters, limit: 20});
  }

  function locate() {
    if (!navigator.geolocation) { setError("Location is unavailable. Enter a place or drop a pin instead."); return; }
    setBusy("location"); setError("");
    const signal = requestSignal();
    navigator.geolocation.getCurrentPosition(({coords}) => {
      if (signal.aborted) return;
      choose({kind: "coordinate", coordinates: {latitude: coords.latitude, longitude: coords.longitude}}, "My current location");
      setPicking(false);
    }, () => { if (!signal.aborted) { setError("Could not access your location. Enter a place or drop a pin instead."); setBusy(undefined); } },
    {timeout: 8000, maximumAge: 30_000});
  }

  async function search(body: SearchForm) {
    const append = !!body.cursor;
    if (!append) clearResults();
    setBusy("search"); setError(""); setLookupMessage("");
    const signal = requestSignal();
    try {
      const reply = await api<Model<"DirectoryPage">>("/directory/search", {method: "POST", json: body, signal});
      if (signal.aborted) return;
      setPage(reply);
      setItems((previous) => append ? [...previous, ...reply.items.filter((item) => !previous.some((old) => old.id === item.id))] : reply.items);
      if (!append) setLastQuery(body);
    } catch (cause) { if (!signal.aborted) setError(explain(cause)); }
    finally { if (!signal.aborted) setBusy(undefined); }
  }

  function submitSearch(event: FormEvent) {
    event.preventDefault();
    if (center) void search({center, radiusKm: radius, listingType: kind, sort, filters, limit: 20});
    else void findArea(term, true);
  }

  function retryWithoutFilters(hospitals: boolean) {
    if (!lastQuery) return;
    const listingType = hospitals ? "hospital" : lastQuery.listingType;
    const nextSort = hospitals ? "recommended" : (lastQuery.sort ?? "recommended");
    const nextFilters = hospitals && lastQuery.filters?.specialtyCode
      ? {specialtyCode: lastQuery.filters.specialtyCode}
      : {};
    setKind(listingType ?? "all"); setSort(nextSort); setRadius(lastQuery.radiusKm); setFilters(nextFilters);
    void search({...lastQuery, listingType, sort: nextSort, filters: nextFilters});
  }

  function numberFilter(name: "minRating" | "minYearsExperience" | "maxFeeMinorUnits", value: string, factor = 1) {
    setFilters({...filters, [name]: value ? Math.round(Number(value) * factor * 10) / 10 : undefined});
  }

  const unavailable = page?.outcome === "sources_unavailable";
  const queriedDoctors = lastQuery?.listingType === "doctor";
  const filtersApplied = Object.values(lastQuery?.filters ?? {}).some((value) => value !== undefined);
  const emptyTitle = unavailable ? "Provider data is temporarily unavailable"
    : page?.outcome === "no_filter_matches" ? queriedDoctors ? "No verified doctors match these filters" : "No providers match these filters"
    : queriedDoctors ? "No verified doctors listed in this area" : "No providers listed in this area";
  const renderedMapMode = process.env.NEXT_PUBLIC_GOOGLE_MAPS_KEY && items.some((item) => item.source === "google_places")
    ? "google" : "independent";
  const mapItems = items.flatMap((item) => item.coordinates && (renderedMapMode === "google" || item.source !== "google_places")
    ? [{id: item.id, name: item.name, coordinates: item.coordinates}] : []);
  const hasMapMarkers = mapItems.length > 0;
  return <div className="stack">
    <section className="panel directory-controls">
      <div className="section-heading"><div><h2>Search area</h2><p>Enter a city, area, or six-digit PIN code. Typed search works with device location turned off.</p></div><MapPin size={23} aria-hidden /></div>
      <form className="inline-form" onSubmit={(event) => { event.preventDefault(); void findArea(term, true); }}>
        <label className="grow"><span className="sr-only">City, area or PIN code</span><input required minLength={2} maxLength={100} value={area}
          placeholder="e.g. Yamunanagar or 201014" onChange={(event) => editArea(event.target.value)} /></label>
        <button className="button secondary" disabled={!!busy}><Search size={16} />{busy === "area" ? "Looking up…" : "Find locations"}</button>
      </form>
      <p className="muted">Locality and PIN data from <a href="https://www.geonames.org/" target="_blank" rel="noreferrer">GeoNames</a>. PIN locations are approximate.</p>
      {lookupMessage && <Status message={lookupMessage} tone="info" />}
      {!!localities.length && <ul className="area-options" aria-label="Matching localities" ref={choices}>
        {localities.map((item) => <li key={item.lookupId}><button type="button" disabled={!!busy} onClick={() => selectLocality(item)}>
          <MapPin size={17} /><span><strong>{item.label}</strong><small>{[item.district, item.stateOrUnionTerritory, item.pinCode].filter(Boolean).join(" · ")}</small></span>
        </button></li>)}
      </ul>}
      <div className="button-row">
        <button className="button secondary" disabled={!!busy} onClick={locate}><LocateFixed size={17} />{busy === "location" ? "Locating…" : "Use my location"}</button>
        <button className="button secondary" aria-expanded={picking} onClick={() => setPicking(!picking)}><Map size={17} />{picking ? "Close pin map" : "Drop a pin"}</button>
      </div>
      {picking && <ProviderMap pin={center?.kind === "coordinate" ? center.coordinates : undefined}
        onPin={(point) => choose({kind: "coordinate", coordinates: point}, "Selected map pin")} />}
      {centerLabel && <p className="selected-location"><MapPin size={15} />Searching from <strong>{centerLabel}</strong></p>}
      <form className="stack" onSubmit={submitSearch}>
        <div className="form-grid search-fields">
          <label>Radius <strong>{radius} km</strong><input aria-label="Radius in kilometers" type="range" min={1} max={50} value={radius}
            onChange={(event) => setRadius(Number(event.target.value))} /></label>
          <label>Provider type<select value={kind} onChange={(event) => setKind(event.target.value as typeof kind)}>
            <option value="all">All providers</option><option value="doctor">Doctors</option><option value="hospital">Hospitals</option><option value="clinic">Clinics</option></select></label>
          <label>Sort by<select value={sort} onChange={(event) => setSort(event.target.value as typeof sort)}>
            <option value="recommended">Recommended match</option><option value="distance">Distance</option><option value="rating">Rating</option><option value="experience">Experience</option><option value="fee">Fee</option></select></label>
        </div>
        {expanded && <div className="form-grid filters">
          <label>Specialty<select value={filters.specialtyCode ?? ""} onChange={(event) => setFilters({...filters, specialtyCode: event.target.value || undefined})}>
            <option value="">Any specialty</option>
            {filters.specialtyCode && !specialties.some(({code}) => code === filters.specialtyCode) && <option value={filters.specialtyCode}>{filters.specialtyCode}</option>}
            {specialties.map(({code, name}) => <option key={code} value={code}>{name}</option>)}</select></label>
          <label>Minimum rating<input type="number" min={0} max={5} step={0.1} value={filters.minRating ?? ""} onChange={(event) => numberFilter("minRating", event.target.value)} /></label>
          <label>Minimum years of experience<input type="number" min={0} value={filters.minYearsExperience ?? ""} onChange={(event) => numberFilter("minYearsExperience", event.target.value)} /></label>
          <label>Maximum fee (₹)<input type="number" min={0} step={0.01} value={filters.maxFeeMinorUnits === undefined ? "" : filters.maxFeeMinorUnits / 100}
            onChange={(event) => numberFilter("maxFeeMinorUnits", event.target.value, 100)} /></label>
          <label>Gender<select value={filters.gender ?? ""} onChange={(event) => setFilters({...filters, gender: event.target.value || undefined})}>
            <option value="">Any gender</option><option value="female">Female</option><option value="male">Male</option><option value="nonbinary">Nonbinary</option></select></label>
          <label>Language<input value={filters.language ?? ""} maxLength={160} placeholder="e.g. English" onChange={(event) => setFilters({...filters, language: event.target.value || undefined})} /></label>
          <label className="checkbox"><input type="checkbox" checked={!!filters.openNow} onChange={(event) => setFilters({...filters, openNow: event.target.checked || undefined})} />Open now</label>
          <button type="button" className="text-button" onClick={() => setFilters({})}>Clear filters</button>
        </div>}
        <div className="button-row"><button type="button" className="button secondary" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}><SlidersHorizontal size={17} />Filters</button>
          <button className="button primary" disabled={(!center && term.length < 2) || !!busy}><Search size={17} />{busy === "search" ? "Searching…" : "Search nearby"}</button></div>
      </form>
    </section>
    {error && <Status message={error} />}
    {page && <section className="stack" aria-label="Nearby providers">
      <div className="section-heading"><div><h2>Nearby results</h2><p>{page.centerLabel} · Straight-line distance · {page.radiusKm} km radius</p>
        {page.requestedRadiusKm && page.radiusKm > page.requestedRadiusKm &&
          <p>Expanded from {page.requestedRadiusKm} km because fewer than five sourced listings were found nearby.</p>}</div>
        {hasMapMarkers && <div className="view-switch"><button aria-pressed={tab === "list"} onClick={() => setTab("list")}>List</button><button aria-pressed={tab === "map"} onClick={() => setTab("map")}>Map</button></div>}</div>
      {page.sources.map((item) => item.source === "osm" && item.dataAsOf &&
        <p className="muted" key={item.source}><a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a> (ODbL). Local coverage varies. Snapshot from {dateLabel(item.dataAsOf)}.</p>)}
      {items.length ? <>
        {tab === "map" && hasMapMarkers && <ProviderMap items={mapItems}
          mode={renderedMapMode} onListing={({id}) => setDetail(items.find((item) => item.id === id))} />}
        <div className="listing-grid">{items.map((item) => <ProviderCard key={item.id} item={item} open={() => setDetail(item)} />)}</div>
        {page.sources.some((item) => item.status === "unavailable") && <Status tone="info" message="Some sources are unavailable. Listing coverage may be limited." />}
        {page.sources.some((item) => item.status === "quota_exceeded") && <Status tone="info" message="Live provider lookup reached its quota. Showing stored, sourced listings where available." />}
        {page.nextCursor && lastQuery && <button className="button secondary" disabled={!!busy}
          onClick={() => page.nextCursor && search({...lastQuery, cursor: page.nextCursor})}>Load more</button>}
      </> : <div className="panel"><Empty icon={<MapPin size={24} />} title={emptyTitle}>
        <p>{unavailable ? "Try again later or explore specialist centers across India."
          : queriedDoctors ? "Try hospitals for this specialty to find their published care teams."
          : page.outcome === "no_filter_matches" ? "Listings with missing details are excluded when a filter requires them."
          : "Your location was found. Try widening the radius to find more listings."}</p>
        {!unavailable && <div className="button-row">
          {filtersApplied && <button className="button secondary" disabled={!!busy} onClick={() => retryWithoutFilters(false)}>Clear filters and search</button>}
          {queriedDoctors && <button className="button primary" disabled={!!busy} onClick={() => retryWithoutFilters(true)}>Show hospitals{lastQuery?.filters?.specialtyCode ? " with this specialty" : " nearby"}</button>}
        </div>}
        <button className="button secondary" onClick={openNationwide}>Search across India</button>
      </Empty></div>}
    </section>}
    {detail && <ProviderDetails item={detail} close={() => setDetail(undefined)} />}
  </div>;
}

function ProviderCard({ item, open }: {item: Listing; open: () => void}) {
  const Icon = item.kind === "doctor" ? Stethoscope : Building2;
  const url = safeLink(item.googleMapsUrl);
  return <article className="panel listing-card">
    <div className="listing-identity"><span className="icon-tile"><Icon size={23} /></span><div><span className="listing-kind">{item.kind}</span><h3>{item.name}</h3></div></div>
    {item.kind === "doctor" && <p>{item.specialties.map(({name}) => name).join(", ")} · {item.facilityName}</p>}
    {item.kind !== "doctor" && !!item.specialties.length && <p>Listed specialties · {item.specialties.map(({name}) => name).join(", ")}</p>}
    {item.address && <p><MapPin size={15} />{item.address}</p>}
    {item.kind !== "doctor" && item.locationPrecision === "area" &&
      <p className="muted">Exact map pin and distance unavailable. Confirm the address before travelling.</p>}
    {item.kind !== "doctor" && <CareTeamLinks team={item.careTeam} />}
    <div className="listing-meta">
      {item.distanceKm !== null && <span className="pill">{item.distanceKm.toLocaleString("en-IN", {maximumFractionDigits: 1})} km</span>}
      {item.rating && <span className="pill"><Star size={14} />{item.rating.score} ({item.rating.reviewCount})</span>}
      {item.hours?.openNow !== null && item.hours?.openNow !== undefined && <span className={`pill ${item.hours.openNow ? "pill-teal" : ""}`}>{item.hours.openNow ? "Open now" : "Closed now"}</span>}
    </div>
    <div className="button-row"><button className="button secondary" onClick={open}>View details</button>
      {url && <a className="text-button" href={url} target="_blank" rel="noreferrer"><ExternalLink size={15} />Google Maps</a>}</div>
    {item.attribution && <small className="muted">{item.attribution}</small>}
    <small className="muted">Checked {item.verifiedOn ? dateLabel(item.verifiedOn) : "date not available"} · {item.source === "google_places" ? "Google Maps" : item.source === "osm" ? "OpenStreetMap" : item.source === "official" ? "Official source" : "Clinic source"}</small>
    {!!item.whyShown?.length && <details><summary>Why this is shown</summary><ul>{item.whyShown.map((reason) => <li key={reason}>{reason}</li>)}</ul></details>}
  </article>;
}

function CareTeamLinks({ team }: {team?: Model<"CareTeamMember">[]}) {
  if (!team?.length) return null;
  return <div>
    <p className="muted">Doctors listed by this facility. Confirm registration and availability with the facility.</p>
    <ul className="evidence-list">{team.map((member) => {
      const href = safeLink(member.sourceUrl);
      return <li key={`${member.name}-${member.sourceUrl}`}>{href
        ? <a href={href} target="_blank" rel="noreferrer">{member.name}<ExternalLink size={13} /></a>
        : member.name}</li>;
    })}</ul>
  </div>;
}

function ProviderDetails({ item, close }: {item: Listing; close: () => void}) {
  const [details, setDetails] = useState<Model<"ListingDetails">>();
  const [error, setError] = useState("");
  const [correction, setCorrection] = useState("");
  const [reporting, setReporting] = useState(false);
  const [reported, setReported] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api<Model<"ListingDetails">>(`/directory/listings/${encodeURIComponent(item.id)}`, {signal: controller.signal})
      .then(setDetails).catch((cause) => { if (!controller.signal.aborted) setError(explain(cause)); });
    return () => controller.abort();
  }, [item.id]);
  const listing = details?.listing ?? item;
  const tel = listing.phone?.replace(/[^+0-9]/g, "");
  const url = safeLink(listing.googleMapsUrl);
  const money = listing.kind === "doctor" && listing.consultationFee ?
    new Intl.NumberFormat("en-IN", {style: "currency", currency: listing.consultationFee.currency}).format(listing.consultationFee.minorUnits / 100) : undefined;
  return <Modal title={item.name} close={close}>
    {!details && !error && <Loading>Loading provider details…</Loading>}{error && <Status message={error} />}
    <dl className="details-list">
      <dt>Address</dt><dd>{listing.address ?? "Unavailable"}</dd>
      <dt>Phone</dt><dd>{tel ? <a href={`tel:${tel}`}>{listing.phone}</a> : "Unavailable"}</dd>
      <dt>Website</dt><dd>{safeLink(listing.website) ? <a href={safeLink(listing.website)} target="_blank" rel="noreferrer">Visit website</a> : listing.website || "Unavailable"}</dd>
      <dt>Hours</dt><dd>{listing.hours?.summary ?? "Unavailable"}</dd>
      {listing.kind === "doctor" && <>
        <dt>Experience</dt><dd>{listing.yearsExperience === null ? "Unavailable" : `${listing.yearsExperience} years`}</dd>
        <dt>Consultation fee</dt><dd>{money ?? "Unavailable"}</dd>
        <dt>Languages</dt><dd>{listing.languages.join(", ") || "Unavailable"}</dd>
        <dt>Qualifications</dt><dd>{listing.credentials.map((entry) => entry.qualifications.join(", ")).filter(Boolean).join("; ") || "Unavailable"}</dd>
      </>}
    </dl>
    {!!listing.specialties.length && <details className="spaced"><summary>Specialty evidence</summary>
      <ul className="simple-list">{listing.specialties.map((tag) => <li key={tag.code}>
        <strong>{tag.name}</strong> · {tag.confidence === undefined ? "Evidence strength unavailable" :
          tag.inferred ? `Name suggests this specialty (${tag.matchedText ?? "name match"}). Confirm with the facility.` :
          tag.confidence >= 0.85 ? "Official department evidence" : tag.confidence >= 0.65 ?
          "Clinic supplied specialty" : "Community mapped specialty; confirm with the facility"}
        {tag.evidence && safeLink(tag.evidence.url) && <> · <a href={safeLink(tag.evidence.url)} target="_blank" rel="noreferrer">Source</a></>}
      </li>)}</ul>
    </details>}
    {!!Object.keys(listing.fieldSources ?? {}).length && <details className="spaced"><summary>Where these details came from</summary>
      <dl className="details-list">{Object.entries(listing.fieldSources ?? {}).map(([field, evidence]) =>
        <div key={field}><dt className="capitalize">{field}</dt><dd>{evidence.source.replaceAll("_", " ")}
          {evidence.checkedOn ? ` · checked ${dateLabel(evidence.checkedOn)}` : " · check date unavailable"}
          {safeLink(evidence.url) && <> · <a href={safeLink(evidence.url)} target="_blank" rel="noreferrer">Source</a></>}</dd></div>)}</dl>
    </details>}
    {!!details?.reviews.length && <section><h3>Reviews</h3><ul className="simple-list">{details.reviews.map((review, index) => {
      const author = safeLink(review.authorUrl);
      return <li key={index}><strong>{author ? <a href={author} target="_blank" rel="noreferrer">{review.authorDisplayName ?? "Reviewer"}</a> : review.authorDisplayName ?? "Reviewer"} · {review.rating}/5</strong>
        {review.text && <p>{review.text}</p>}</li>;
    })}</ul></section>}
    {url && <a className="button secondary" href={url} target="_blank" rel="noreferrer"><ExternalLink size={16} />Open in Google Maps</a>}
    {listing.attribution && <p className="muted">{listing.attribution}</p>}
    {listing.sourceUrl && <p className="muted">Source: <a href={safeLink(listing.sourceUrl)} target="_blank" rel="noreferrer">{listing.source === "google_places" ? "Google Maps" : "View source"}</a></p>}
    {reported ? <Status tone="info" message="Thank you. Your correction was received for review." /> :
      <form className="stack spaced" onSubmit={async (event) => {
        event.preventDefault();
        if (!correction.trim()) return;
        setReporting(true); setError("");
        try {
          await api("/feedback", {method: "POST", key: crypto.randomUUID(), json: {
            category: "directory", assessmentId: null, comment: `Listing ${item.id}: ${correction.trim()}`,
          }});
          setReported(true);
        } catch (cause) { setError(explain(cause)); }
        finally { setReporting(false); }
      }}>
        <label>Report wrong information<textarea value={correction} maxLength={850} rows={2}
          placeholder="Tell us which detail is incorrect." onChange={(event) => setCorrection(event.target.value)} /></label>
        <button className="button secondary" disabled={reporting || !correction.trim()}>{reporting ? "Sending…" : "Send correction"}</button>
      </form>}
  </Modal>;
}

function Nationwide({ initialSpecialty }: {initialSpecialty?: string}) {
  const [needs, setNeeds] = useState<Model<"CareNeed">[]>([]);
  const [choices, setChoices] = useState<Model<"CareNeed">[]>();
  const [lookup, setLookup] = useState({value: "", submitted: false});
  const [selection, setSelection] = useState<NationalSelection | undefined>(initialSpecialty ? {specialtyCode: initialSpecialty} : undefined);
  const [listingType, setListingType] = useState<"all" | "hospital" | "doctor">("all");
  const [directory, setDirectory] = useState<Model<"NationalDirectory">>();
  const [facilityFilters, setFacilityFilters] = useState<Record<string, string | undefined>>({});
  const [map, setMap] = useState(false);
  const filterForm = useRef<HTMLFormElement>(null);
  const accreditedOnly = facilityFilters.nabhOnly === "true";
  const [catalogError, setCatalogError] = useState("");
  const [lookupError, setLookupError] = useState("");
  const [searchError, setSearchError] = useState("");
  const [loading, setLoading] = useState(false);
  const [retry, setRetry] = useState(0);
  const selectedCode = selection?.need ?? selection?.specialtyCode ?? "";
  const label = needs.find((item) => item.code === selectedCode)?.name ?? selectedCode.replaceAll("-", " ");

  useEffect(() => {
    const controller = new AbortController();
    setCatalogError("");
    api<Model<"CareNeeds">>("/directory/care-needs", {signal: controller.signal})
      .then((data) => setNeeds([...data.items].sort((a, b) => a.name.localeCompare(b.name, "en-IN"))))
      .catch((cause) => { if (!controller.signal.aborted) setCatalogError(explain(cause)); });
    return () => controller.abort();
  }, [retry]);

  useEffect(() => {
    if (!selection) return;
    const controller = new AbortController();
    setLoading(true); setDirectory(undefined); setSearchError("");
    api<Model<"NationalDirectory">>(query("/directory/specialist-centers", {...selection, listingType, ...facilityFilters}), {signal: controller.signal})
      .then((data) => { if (!controller.signal.aborted) setDirectory(data); })
      .catch((cause) => { if (!controller.signal.aborted) setSearchError(explain(cause)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [selection, listingType, facilityFilters, retry]);

  useEffect(() => {
    const term = lookup.value.trim();
    if (selection || term.length < 2) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const data = await api<Model<"CareNeeds">>(query("/directory/care-needs", {q: term}), {signal: controller.signal});
        if (controller.signal.aborted) return;
        if (lookup.submitted && data.items.length === 1) setSelection({need: data.items[0].code});
        else setChoices(data.items);
      } catch (cause) { if (!controller.signal.aborted) setLookupError(explain(cause)); }
    }, lookup.submitted ? 0 : 220);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [lookup, selection]);

  function edit(value: string, submitted = false) {
    setSelection(undefined); setDirectory(undefined); setChoices(undefined); setLookupError("");
    setLookup({value, submitted});
  }

  function choose(code: string) {
    setLookup({value: "", submitted: false}); setChoices(undefined); setDirectory(undefined); setLookupError("");
    setSelection(code ? {need: code} : undefined);
  }

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const filters = Object.fromEntries(Array.from(values, ([key, value]) => [key, String(value).trim() || undefined]));
    if (Object.values(filters).some(Boolean)) setListingType("hospital");
    setFacilityFilters({...filters, nabhOnly: accreditedOnly ? "true" : undefined});
  }

  function toggleAccreditation() {
    setListingType("hospital");
    setFacilityFilters({...facilityFilters, nabhOnly: accreditedOnly ? undefined : "true"});
  }

  const markers = (directory?.items ?? []).flatMap((item) =>
    item.kind === "hospital" && item.coordinates ? [{id: item.id, name: item.name, coordinates: item.coordinates}] : []);
  const filtersApplied = Object.values(facilityFilters).some(Boolean);
  const lookingUp = !selection && lookup.value.trim().length >= 2 && !choices && !lookupError;
  return <div className="stack">
    <section className="panel national-search">
      <div className="section-heading"><div><h2>What care are you looking for?</h2><p>Search by specialty, type of doctor, or care need.</p></div><Globe2 size={25} aria-hidden /></div>
      <form className="inline-form" onSubmit={(event) => { event.preventDefault(); edit(lookup.value, true); }}>
        <label className="grow"><span className="sr-only">Care need</span><input value={lookup.value} onChange={(event) => edit(event.target.value)} minLength={2}
          maxLength={80} required placeholder="e.g. skin, urologist, heart surgery" /></label>
        <button className="button primary"><Search size={17} />Find care</button>
      </form>
      {lookingUp && <Loading>Finding matching specialties…</Loading>}
      {lookupError && <Status message={lookupError} />}
      {!selection && choices && (choices.length ? <ul className="area-options" aria-label="Matching care needs">
        {choices.map((item) => <li key={item.code}><button type="button" onClick={() => choose(item.code)}>{item.name}</button></li>)}
      </ul> : <Status tone="info" message="No matching specialty found. Try another term or browse the full list." />)}
      {!!needs.length && <label className="specialty-picker">Browse all specialties and care needs<select value={selectedCode} onChange={(event) => choose(event.target.value)}>
        <option value="">Choose from {needs.length} options</option>
        {needs.map((item) => <option key={item.code} value={item.code}>{item.name}</option>)}</select></label>}
      {catalogError && <><Status message={catalogError} /><button className="button secondary" onClick={() => setRetry(retry + 1)}>Retry specialty list</button></>}
    </section>
    {selection && <section className="stack">
      <div className="section-heading"><div><h2 className="capitalize">{label}</h2><p>Official departments and community mapped hospitals · Partial coverage</p></div>
        <label><span className="sr-only">Listing type</span><select value={listingType} onChange={(event) => setListingType(event.target.value as typeof listingType)}>
          <option value="all" disabled={filtersApplied}>All listings</option><option value="hospital">Hospitals</option><option value="doctor" disabled={filtersApplied}>Verified doctors</option></select></label></div>
      <details className="panel">
        <summary>Filter hospitals by location and services</summary>
        <form ref={filterForm} className="stack" onSubmit={applyFilters}>
          <div className="form-grid filters">
            <label>State or union territory<input name="state" maxLength={100} placeholder="e.g. Kerala" /></label>
            <label>City<input name="city" maxLength={100} placeholder="e.g. Alappuzha" /></label>
            <label>PIN code<input name="pinCode" inputMode="numeric" pattern="[1-9][0-9]{5}" maxLength={6} /></label>
            <label>Ownership<select name="ownership"><option value="">Any ownership</option>
              <option value="government">Government</option><option value="private">Private</option></select></label>
            <label className="checkbox"><input name="pmjayOnly" value="true" type="checkbox" />PM-JAY listed</label>
            <label className="checkbox"><input name="emergencyOnly" value="true" type="checkbox" />24-hour emergency department</label>
          </div>
          <div className="button-row">
            <button className="button primary">Apply filters</button>
            <button type="button" className="button secondary" onClick={() => {filterForm.current?.reset(); setFacilityFilters({});}}>Clear filters</button>
          </div>
        </form>
      </details>
      <div className="button-row">
        <button className="button secondary" aria-pressed={accreditedOnly} onClick={toggleAccreditation}>
          {accreditedOnly ? "Show all sourced centers" : "Top centers by NABH accreditation"}
        </button>
        {!!markers.length && <button className="button secondary" aria-pressed={map} onClick={() => setMap(!map)}>
          <Map size={17} />{map ? "Hide map" : "Show map"}
        </button>}
      </div>
      {accreditedOnly && <p className="muted">Current NABH certificate with the selected specialty in scope. Confirm services with the campus.</p>}
      {map && !!markers.length && <div className="stack">
        <p className="muted">Showing {markers.length} listings with OpenStreetMap coordinates.</p>
        <ProviderMap items={markers} onListing={({id}) => document.getElementById(`center-${id}`)?.scrollIntoView({block: "center"})} />
      </div>}
      {loading && <Loading>Finding specialist listings…</Loading>}
      {searchError && <><Status message={searchError} /><button className="button secondary" onClick={() => setRetry(retry + 1)}>Retry search</button></>}
      {directory && (directory.items.length ? <div className="listing-grid">{directory.items.map((item) => {
        const isDoctor = item.kind === "doctor";
        const Icon = isDoctor ? Stethoscope : Building2;
        const url = safeLink(item.googleMapsUrl);
        return <article className="panel listing-card national-card" key={item.id} id={`center-${item.id}`}>
          <div className="listing-identity"><span className="icon-tile"><Icon size={22} /></span><div>
            <span className="listing-kind">{isDoctor ? "Verified doctor" : item.dataSource === "openstreetmap" ? "Community mapped hospital" : "Hospital department"}</span><h3>{item.name}</h3></div></div>
          <p><MapPin size={15} />{isDoctor ? item.facilityName : item.address ?? "Address not available"}</p>
          {!isDoctor && item.specialtyMatchConfidence !== undefined &&
            <p className="muted">Specialty evidence match: {Math.round(item.specialtyMatchConfidence * 100)}% heuristic · {item.dataSource === "official" ? "official department source" : "community tag; confirm with hospital"}</p>}
          {!isDoctor && item.dataSource === "official" && <details>
            <summary>Campus details</summary>
            <dl className="evidence-list">
              <div><dt>Ownership</dt><dd>{item.ownership ?? "Not available"}</dd></div>
              <div><dt>Phone</dt><dd>{item.phone ?? "Not available"}</dd></div>
              <div><dt>NABH scope</dt><dd>{item.nabhValidThrough ? `Valid through ${dateLabel(item.nabhValidThrough)}` : "Not available"}</dd></div>
              <div><dt>NABL laboratory status</dt><dd>{item.nabl ? "Listed" : "Not available"}</dd></div>
              <div><dt>PM-JAY</dt><dd>{item.pmjay ? "Listed. Confirm your package with the hospital." : "Not available"}</dd></div>
              <div><dt>24-hour emergency department</dt><dd>{item.emergency24x7 ? "Listed" : "Not available"}</dd></div>
              <div><dt>Ambulance</dt><dd>{item.ambulance ? "Listed" : "Not available"}</dd></div>
              <div><dt>Beds</dt><dd>{item.beds ?? "Not available"}</dd></div>
              <div><dt>Website</dt><dd>{item.website ? <a href={safeLink(item.website)} target="_blank" rel="noreferrer">Hospital website</a> : "Not available"}</dd></div>
            </dl>
          </details>}
          {isDoctor && <p>{item.specialties.map(({name}) => name).join(", ")}</p>}
          {!isDoctor && <CareTeamLinks team={item.careTeam} />}
          <ul className="evidence-list">{item.evidence.map(({url: link, label: sourceLabel, checkedOn, type}) => {
            const href = safeLink(link);
            return <li key={`${type}-${link}`}>{href ? <a href={href} target="_blank" rel="noreferrer">{sourceLabel}<ExternalLink size={13} /></a> : sourceLabel}
              <small>Checked {dateLabel(checkedOn)}</small></li>;
          })}</ul>
          {url && <a className="button secondary" href={url} target="_blank" rel="noreferrer"><ExternalLink size={16} />Google Maps</a>}
        </article>;
      })}</div> : <div className="panel"><Empty icon={<Building2 size={25} />} title="No matching listings">
        <p>{filtersApplied ? "Try clearing the filters or searching a different city or state." : "Try another specialty or select all listings."}</p></Empty></div>)}
    </section>}
  </div>;
}
