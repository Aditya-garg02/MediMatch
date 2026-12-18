"use client";

import { CircleAlert, HeartPulse, LoaderCircle, Phone, X } from "lucide-react";
import { useEffect, useId, useRef, type ReactNode } from "react";
import type { Model } from "../lib/api";

const emergencyExplanations: Record<Model<"EmergencyWarningSign">, { label: string; explanation: string }> = {
  chestPain: {label: "Chest pain, pressure or tightness", explanation: "Chest symptoms like these can have serious heart or lung causes that need immediate assessment."},
  strokeSigns: {label: "Possible stroke warning signs", explanation: "Changes such as facial drooping or slurred speech can indicate a stroke, even if they improve."},
  severeBleeding: {label: "Severe bleeding", explanation: "Heavy or uncontrolled bleeding can cause dangerous blood loss."},
  selfHarm: {label: "Suicide or self-harm concerns", explanation: "These concerns can put someone's immediate safety at risk."},
  breathingDifficulty: {label: "Severe difficulty breathing", explanation: "Severe breathing trouble can have several causes that need immediate assessment."},
};

export function Brand() {
  return <span className="brand"><span className="brand-mark"><HeartPulse size={21} aria-hidden /></span><span>Medi<span>Match</span></span></span>;
}

export function Status({ message, tone = "error" }: {message: string; tone?: "error" | "info"}) {
  return <div className={`notice notice-${tone}`} role={tone === "error" ? "alert" : "status"}>
    <CircleAlert size={18} aria-hidden /><span>{message}</span>
  </div>;
}

export function Loading({ children }: {children: ReactNode}) {
  return <div className="loading" role="status"><LoaderCircle size={19} className="spin" aria-hidden />{children}</div>;
}

export function Empty({ icon, title, children }: {icon: ReactNode; title: string; children: ReactNode}) {
  return <div className="empty"><div className="icon-tile">{icon}</div><h3>{title}</h3><div>{children}</div></div>;
}

export function Emergency({ action, disclaimer }: {action: Model<"EmergencyAction">; disclaimer: string}) {
  return <section className="emergency-result" role="alert">
    <CircleAlert size={28} aria-hidden /><div><h2>Get emergency help now</h2><p>{action.message}</p>
    <a className="button danger-button" href={action.callUri}><Phone size={17} aria-hidden />Call {action.number}</a> <a className="button secondary" href="tel:108">Ambulance 108 (where available)</a>
    {!!action.warningSigns?.length && <div className="emergency-explanation">
      <h3>Why this alert appeared</h3>
      <ul>{action.warningSigns.map((sign) => {
        const {label, explanation} = emergencyExplanations[sign];
        return <li key={sign}><strong>{label}.</strong> {explanation}</li>;
      })}</ul>
    </div>}
    <p className="muted">{disclaimer}</p></div>
  </section>;
}

export function PageHeading({ title, children }: {title: string; children: ReactNode}) {
  return <header className="page-heading"><h1>{title}</h1><p>{children}</p></header>;
}

export function Modal({ title, close, children }: {title: string; close: () => void; children: ReactNode}) {
  const ref = useRef<HTMLDialogElement>(null);
  const heading = useId();
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return <dialog ref={ref} className="dialog" aria-labelledby={heading} onCancel={(event) => { event.preventDefault(); close(); }}>
    <div className="dialog-head"><h2 id={heading}>{title}</h2><button type="button" className="icon-button" aria-label="Close" onClick={close}><X size={21} /></button></div>
    {children}
  </dialog>;
}
