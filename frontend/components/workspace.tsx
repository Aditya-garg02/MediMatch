"use client";

import Image from "next/image";
import {
  Activity, BedDouble, ChevronRight, CircleUserRound, History as HistoryIcon, FileHeart, FileText,
  Globe2, House, LockKeyhole, MapPin, Menu, MessageSquareText, Phone, Settings2, ShieldCheck, Stethoscope,
} from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Model } from "../lib/api";
import { Account, SignIn } from "./account";
import { Admin } from "./admin";
import { Directory } from "./directory";
import { History } from "./history";
import { Intake } from "./intake";
import { DemoAssessment } from "./demo-assessment";
import { Brand, Status } from "./ui";

type View = "home" | "assess" | "nearby" | "nationwide" | "history" | "settings" | "admin";
type Mode = "report" | "symptoms";
const navigation = [
  { id: "home", title: "Overview", icon: House },
  { id: "assess", title: "New assessment", icon: Stethoscope },
  { id: "nearby", title: "Find nearby care", icon: MapPin },
  { id: "nationwide", title: "Specialist centers", icon: Globe2 },
  { id: "history", title: "Report history", icon: HistoryIcon },
] as const;

export function Workspace({ localInbox, syntheticOnly, publicDemo = false }: { localInbox?: string; syntheticOnly: boolean; publicDemo?: boolean }) {
  const [view, setView] = useState<View>("home");
  const [intake, setIntake] = useState<Mode>("report");
  const [specialty, setSpecialty] = useState<string>();
  const [user, setUser] = useState<Model<"User"> | null>(null);
  const [auth, setAuth] = useState(false);
  const [mobileNav, setMobileNav] = useState(false);
  const [sessionLoading, setSessionLoading] = useState(true);

  useEffect(() => {
    if (publicDemo) { setSessionLoading(false); return; }
    const controller = new AbortController();
    api<Model<"User">>("/me", {signal: controller.signal}).then(setUser, () => {}).finally(() => {
      if (!controller.signal.aborted) setSessionLoading(false);
    });
    return () => controller.abort();
  }, [publicDemo]);

  useEffect(() => {
    if (!mobileNav) return;
    function close(event: KeyboardEvent) { if (event.key === "Escape") setMobileNav(false); }
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [mobileNav]);

  function go(next: View) {
    setView(next);
    setMobileNav(false);
    window.scrollTo({top: 0});
  }

  function openCare(next: "nearby" | "nationwide", code?: string) {
    setSpecialty(code);
    go(next);
  }

  function start(mode: Mode) {
    setIntake(mode);
    go("assess");
  }

  const currentLabel = navigation.find((item) => item.id === view)?.title ?? (view === "admin" ? "Manage directory" : "Settings");
  const activeUser = user?.email.split("@")[0] ?? "Guest";

  return <div className="shell">
    <a className="skip-link" href="#workspace-main">Skip to content</a>
    <aside className={`sidebar ${mobileNav ? "sidebar-open" : ""}`} aria-label="Workspace navigation">
      <button className="brand-button" onClick={() => go("home")} aria-label="MediMatch overview"><Brand /></button>
      <div className="nav-group"><span className="nav-label">WORKSPACE</span>
        <nav aria-label="Main navigation">
          {navigation.filter(({id}) => !publicDemo || id !== "history").map(({ id, title, icon: Icon }) => <button key={id} type="button"
            aria-current={view === id ? "page" : undefined} className={`nav-link ${view === id ? "is-current" : ""}`}
            onClick={() => id === "nearby" || id === "nationwide" ? openCare(id) : go(id)}>
            <Icon size={18} aria-hidden />{title}
          </button>)}
        </nav>
      </div>
      {!publicDemo && <div className="nav-group account-nav"><span className="nav-label">ACCOUNT</span>
        <button className={`nav-link ${view === "settings" ? "is-current" : ""}`} aria-current={view === "settings" ? "page" : undefined}
          onClick={() => go("settings")}><Settings2 size={18} aria-hidden />Settings & privacy</button>
        {user?.role === "directory_admin" && <button className={`nav-link ${view === "admin" ? "is-current" : ""}`}
          aria-current={view === "admin" ? "page" : undefined} onClick={() => go("admin")}><ShieldCheck size={18} aria-hidden />Manage directory</button>}
      </div>}
      <div className="sidebar-foot">
        <div className="privacy-note"><span className="privacy-icon"><ShieldCheck size={18} aria-hidden /></span><div><strong>Privacy first</strong><p>You control your health data.</p></div></div>
        {!publicDemo && <button className="sidebar-profile" onClick={() => user ? go("settings") : setAuth(true)}>
          <span className="avatar">{user ? activeUser.slice(0, 1).toUpperCase() : <CircleUserRound size={21} aria-hidden />}</span>
          <span><strong>{user ? activeUser : "Guest workspace"}</strong><small>{user ? "Account settings" : "Sign in to save reports"}</small></span>
          <ChevronRight size={16} aria-hidden />
        </button>}
      </div>
    </aside>
    {mobileNav && <button className="mobile-overlay" aria-label="Close navigation" onClick={() => setMobileNav(false)} />}
    <div className="workspace">
      <header className="topbar">
        <button type="button" className="icon-button hamburger" aria-label="Open navigation" aria-expanded={mobileNav} onClick={() => setMobileNav(!mobileNav)}><Menu size={22} /></button>
        <div className="crumb"><House size={16} aria-hidden /><ChevronRight size={13} aria-hidden /><strong>{currentLabel}</strong></div>
        <div className="top-actions">
          <a href="tel:112" className="emergency-link" aria-label="Emergency 112"><Phone size={15} aria-hidden /><span>Emergency</span><strong>112</strong></a>
          {!publicDemo && <button className="top-account" onClick={() => user ? go("settings") : setAuth(true)}>
            <CircleUserRound size={17} aria-hidden /><span>{user ? "Account" : "Sign in"}</span>
          </button>}
        </div>
      </header>
      <main className="main" id="workspace-main">
        {publicDemo && <Status tone="info" message="Public portfolio demo. Search real public directory listings and try built-in fictional assessments. Personal medical uploads, accounts and history are disabled here." />}
        {view === "home" && <Overview user={user} start={start} openCare={openCare} publicDemo={publicDemo} />}
        {view === "assess" && (publicDemo ? <DemoAssessment key={`demo-${intake}`} mode={intake} openCare={openCare} /> : <Intake key={`intake-${intake}`} mode={intake} user={user}
          syntheticOnly={syntheticOnly} sessionLoading={sessionLoading} signIn={() => setAuth(true)} openCare={openCare} />)}
        {(view === "nearby" || view === "nationwide") && <Directory key={`${view}:${specialty ?? ""}`} mode={view}
          initialSpecialty={specialty} switchMode={(next) => openCare(next, specialty)} />}
        {view === "history" && <History key={user?.id ?? "guest"} user={user} signIn={() => setAuth(true)} start={start}
          openCare={openCare} privacy={() => go("settings")} />}
        {view === "settings" && <Account user={user} signIn={() => setAuth(true)} signedOut={() => { setUser(null); go("home"); }} />}
        {view === "admin" && user?.role === "directory_admin" && <Admin />}
        <footer className="footer"><span>MediMatch provides decision support. A clinician should confirm the cause.</span>
          {!publicDemo && <button className="text-button" onClick={() => go("settings")}>Privacy settings</button>}</footer>
      </main>
    </div>
    {auth && <SignIn localInbox={localInbox} close={() => setAuth(false)} signedIn={(profile) => { setUser(profile); setAuth(false); }} />}
  </div>;
}

function Overview({ user, start, openCare, publicDemo }: {
  user: Model<"User"> | null;
  start: (mode: Mode) => void;
  openCare: (mode: "nearby" | "nationwide") => void;
  publicDemo: boolean;
}) {
  return <>
    <div className="overview-heading">
      <div><h1>{user ? "Welcome back" : "Welcome to MediMatch"}</h1><p>Your health information and care options, in one place.</p></div>
      <span className="coverage-pill"><Globe2 size={16} aria-hidden />Available across India</span>
    </div>
    <section className="hero" aria-labelledby="hero-heading">
      <div className="hero-image"><Image src="/consultation.png" alt="" fill sizes="(max-width: 640px) 100vw, 65vw" priority /></div>
      <div className="hero-content">
        <div className="hero-kicker"><Activity size={16} aria-hidden />YOUR CARE WORKSPACE</div>
        <h2 id="hero-heading">Find your next<br className="desktop-break" /> step in care.</h2>
        <p>Understand a medical report, check your symptoms, or find the right specialist for your needs.</p>
        <button className="button hero-button" onClick={() => start("report")}><FileHeart size={18} aria-hidden />Start an assessment</button>
      </div>
    </section>
    <section className="overview-section" aria-labelledby="assessment-actions">
      <div className="section-heading"><div><h2 id="assessment-actions">Start an assessment</h2><p>Choose how you’d like to share your health information.</p></div></div>
      <div className="action-grid">
        <button className="action-card" onClick={() => start("report")}>
          <span className="icon-tile"><FileText size={24} aria-hidden /></span><ChevronRight className="card-chevron" size={20} aria-hidden />
          <strong>{publicDemo ? "Try a sample report" : "Upload a medical report"}</strong><span className="action-copy">{publicDemo ? "Explore fictional lab findings and the recommended specialist." : "Review findings from a lab report, prescription, or discharge summary."}</span>
          <span className="card-meta">{publicDemo ? "FICTIONAL EXAMPLE" : "PDF, JPG, PNG"}</span>
        </button>
        <button className="action-card" onClick={() => start("symptoms")}>
          <span className="icon-tile blue-tile"><MessageSquareText size={23} aria-hidden /></span><ChevronRight className="card-chevron" size={20} aria-hidden />
          <strong>{publicDemo ? "Try sample symptoms" : "Describe your symptoms"}</strong><span className="action-copy">{publicDemo ? "Explore example possible causes and clinician questions." : "Type or record what you’re experiencing and review your next steps."}</span>
          <span className="card-meta">{publicDemo ? "FICTIONAL EXAMPLE" : "TEXT OR VOICE"}</span>
        </button>
      </div>
    </section>
    <section className="overview-section" aria-labelledby="directory-actions">
      <div className="section-heading"><div><h2 id="directory-actions">Find the right care</h2><p>Search close to home or explore specialist centers across India.</p></div></div>
      <div className="action-grid">
        <button className="care-action" onClick={() => openCare("nearby")}>
          <span className="icon-tile"><MapPin size={22} aria-hidden /></span><span><strong>Find nearby care</strong><small>Doctors, clinics and hospitals within 1–50 km</small></span><ChevronRight size={18} aria-hidden />
        </button>
        <button className="care-action" onClick={() => openCare("nationwide")}>
          <span className="icon-tile warm-tile"><BedDouble size={23} aria-hidden /></span><span><strong>Specialist centers</strong><small>Find hospital departments across India by specialty</small></span><ChevronRight size={18} aria-hidden />
        </button>
      </div>
    </section>
    <div className="subtle-info"><LockKeyhole size={15} aria-hidden />{publicDemo ? "Use the examples provided. They contain no personal health information." : "Sign in before sharing health information. Saving reports is optional."}</div>
  </>;
}
