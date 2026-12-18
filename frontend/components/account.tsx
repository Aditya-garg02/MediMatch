"use client";

import { KeyRound, LockKeyhole, Mail, ShieldCheck, Trash2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { api, ApiError, explain, type Model } from "../lib/api";
import { Empty, Loading, Modal, PageHeading, Status } from "./ui";

export function SignIn({ close, signedIn, localInbox }: {
  close: () => void;
  signedIn: (profile: Model<"User">) => void;
  localInbox?: string;
}) {
  const [email, setEmail] = useState("");
  const [otp, setOtp] = useState("");
  const [challenge, setChallenge] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true); setError("");
    try {
      if (challenge) {
        signedIn(await api<Model<"User">>("/auth/otp/sessions", {method: "POST", json: {challengeId: challenge, code: otp}}));
      } else {
        const reply = await api<Model<"OtpChallenge">>("/auth/otp/challenges", {method: "POST", json: {email: email.trim()}});
        setChallenge(reply.challengeId);
      }
    } catch (cause) {
      setError(explain(cause));
    } finally { setBusy(false); }
  }

  const challengeTitle = localInbox ? "Check the local inbox" : "Check your email";
  return <Modal title={challenge ? challengeTitle : "Sign in to MediMatch"} close={close}>
    {localInbox ? <p className="muted">
      {challenge ? `Find the six-digit code for ${email.trim()} in the ` : "Use a demo address such as demo@example.test. Sign-in codes go to the "}
      <a className="text-button" href={localInbox} target="_blank" rel="noreferrer">local inbox</a>.
    </p> : <p className="muted">
      {challenge ? `Enter the six-digit code sent to ${email.trim()}.` : "We’ll send a one-time code to sign you in or create your account."}
    </p>}
    {error && <Status message={error} />}
    <form onSubmit={submit} className="stack">
      {challenge ? <label>Verification code<input autoFocus type="text" autoComplete="one-time-code" inputMode="numeric"
        pattern="[0-9]{6}" maxLength={6} required value={otp} onChange={(event) => setOtp(event.target.value)} /></label>
        : <label>Email address<input autoFocus type="email" autoComplete="email" required maxLength={254}
          placeholder="you@example.com" value={email} onChange={(event) => setEmail(event.target.value)} /></label>}
      <button className="button primary" disabled={busy}>{challenge ? <KeyRound size={17} /> : <Mail size={17} />}
        {busy ? "Please wait…" : challenge ? "Verify code" : "Send sign-in code"}</button>
      {challenge && <button type="button" className="text-button" disabled={busy} onClick={() => { setChallenge(undefined); setOtp(""); setError(""); }}>
        Change email or request another code</button>}
    </form>
  </Modal>;
}

const purposeNames: Record<Model<"Purpose">, string> = {
  intake_processing: "Process health information", history: "Save reports and assessments", external_processing: "Allow external processing",
};

export function Account({ user, signIn, signedOut }: {user: Model<"User"> | null; signIn: () => void; signedOut: () => void}) {
  const [notice, setNotice] = useState<Model<"PrivacyNotice">>();
  const [consents, setConsents] = useState<Model<"Consent">[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string>();
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [pendingWithdrawal, setPendingWithdrawal] = useState<Model<"Purpose">>();

  useEffect(() => {
    if (!user) return;
    const controller = new AbortController();
    Promise.all([api<Model<"PrivacyNotice">>("/privacy/notice", {signal: controller.signal}),
      api<Model<"Consent">[]>("/me/consents", {signal: controller.signal})]).then(([policy, current]) => {
        setNotice(policy); setConsents(current);
      }).catch((cause) => { if (!controller.signal.aborted) setError(explain(cause)); });
    return () => controller.abort();
  }, [user]);

  async function update(purpose: Model<"Purpose">, value: boolean) {
    if (!notice) return;
    setError(""); setBusy(purpose);
    try {
      const item = await api<Model<"Consent">>(`/me/consents/${purpose}`, {method: "PUT", json: {noticeVersion: notice.version, granted: value}});
      setConsents((current) => [...current.filter((old) => old.purpose !== purpose), item]);
      setPendingWithdrawal(undefined);
    } catch (cause) { setError(explain(cause)); setPendingWithdrawal(undefined); }
    finally { setBusy(undefined); }
  }

  async function end(deleteAccount: boolean) {
    setError(""); setBusy("account");
    try {
      await api(deleteAccount ? "/me" : "/auth/sessions/current", {method: "DELETE"});
      signedOut();
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) signedOut();
      else { setError(explain(cause)); setDeleteOpen(false); }
    } finally { setBusy(undefined); }
  }

  return <>
    <PageHeading title="Settings & privacy">Manage your sign-in and how your health information is handled.</PageHeading>
    {error && <Status message={error} />}
    {!user ? <section className="panel"><Empty icon={<LockKeyhole size={25} />} title="Sign in to manage your privacy">
      <button className="button primary" onClick={signIn}>Sign in</button></Empty></section>
      : <div className="stack">
        <section className="panel"><div className="section-heading"><div><h2>Account</h2><p>{user.email}</p></div>
          <button className="button secondary" disabled={!!busy} onClick={() => end(false)}>Sign out</button></div></section>
        <section className="panel">
          <div className="section-heading"><div><h2>Data permissions</h2><p>You can change each permission here.</p></div><ShieldCheck size={23} aria-hidden /></div>
          {notice ? notice.purposes.map(({purpose, description}) => {
            const current = consents.some((item) => item.purpose === purpose && item.noticeVersion === notice.version && item.granted);
            return <div className="settings-row" key={purpose}><div><strong>{purposeNames[purpose]}</strong><p>{description}</p></div>
              <button className={`button ${current ? "secondary" : "primary"}`} disabled={!!busy} onClick={() => {
                if (current && purpose !== "external_processing") setPendingWithdrawal(purpose);
                else void update(purpose, !current);
              }}>{busy === purpose ? "Saving…" : current ? "Withdraw" : "Allow"}</button></div>;
          }) : !error && <Loading>Loading permissions…</Loading>}
        </section>
        <section className="panel">
          <div className="section-heading"><div><h2>Delete account</h2><p>Remove access to your account and request permanent deletion of its data.</p></div>
            <button className="button danger-outline" disabled={!!busy} onClick={() => setDeleteOpen(true)}><Trash2 size={16} />Delete account</button></div>
        </section>
      </div>}
    {pendingWithdrawal && <Modal title="Withdraw permission?" close={() => !busy && setPendingWithdrawal(undefined)}>
      <p>{pendingWithdrawal === "history" ? "Saved reports and assessments will be deleted." : "Reports and assessments associated with this account will be deleted."}</p>
      <div className="button-row"><button className="button secondary" disabled={!!busy} onClick={() => setPendingWithdrawal(undefined)}>Cancel</button>
        <button className="button danger-button" disabled={!!busy} onClick={() => update(pendingWithdrawal, false)}>{busy ? "Withdrawing…" : "Withdraw permission"}</button></div>
    </Modal>}
    {deleteOpen && <Modal title="Permanently delete your account?" close={() => !busy && setDeleteOpen(false)}>
      <p>Your reports, history and account will become inaccessible and be removed.</p>
      <div className="button-row"><button className="button secondary" disabled={!!busy} onClick={() => setDeleteOpen(false)}>Cancel</button>
        <button className="button danger-button" disabled={!!busy} onClick={() => end(true)}>{busy ? "Deleting…" : "Delete account"}</button></div>
    </Modal>}
  </>;
}
