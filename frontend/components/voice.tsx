"use client";

import { Mic, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, explain, type Model } from "../lib/api";
import { Status } from "./ui";

export function Voice({ receipt, setTranscript }: {receipt: string; setTranscript: (text: string) => void}) {
  const [state, setState] = useState<"idle" | "request" | "recording" | "transcribing">("idle");
  const [error, setError] = useState("");
  const recorder = useRef<MediaRecorder>(null);
  const stream = useRef<MediaStream>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const controller = useRef<AbortController>(null);
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (timer.current) clearTimeout(timer.current);
      if (recorder.current?.state === "recording") recorder.current.stop();
      stream.current?.getTracks().forEach((track) => track.stop());
      controller.current?.abort();
    };
  }, []);

  async function start() {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setError("Your browser cannot record audio here. You can type your symptoms instead."); return;
    }
    setError(""); setState("request");
    try {
      const audio = await navigator.mediaDevices.getUserMedia({audio: true});
      if (!mounted.current) { audio.getTracks().forEach((track) => track.stop()); return; }
      stream.current = audio;
      const candidates = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm"];
      const mime = candidates.find((value) => MediaRecorder.isTypeSupported(value));
      if (!mime) throw new Error("format");
      const active = new MediaRecorder(audio, {mimeType: mime});
      const chunks: Blob[] = [];
      active.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
      active.onstop = async () => {
        audio.getTracks().forEach((track) => track.stop());
        if (timer.current) clearTimeout(timer.current);
        if (!mounted.current) return;
        setState("transcribing");
        const type = mime.split(";")[0];
        const form = new FormData();
        form.append("file", new Blob(chunks, {type}), "recording." + (type === "audio/mp4" ? "mp4" : "webm"));
        form.append("locale", "en-IN"); form.append("screenToken", receipt);
        controller.current = new AbortController();
        try {
          const transcript = await api<Model<"Transcript">>("/intake/transcriptions", {method: "POST", body: form, signal: controller.current.signal});
          if (mounted.current) setTranscript(transcript.text);
        } catch (cause) { if (mounted.current) setError(explain(cause)); }
        finally { if (mounted.current) setState("idle"); }
      };
      recorder.current = active;
      active.start();
      setState("recording");
      timer.current = setTimeout(() => { if (active.state === "recording") active.stop(); }, 55_000);
    } catch {
      stream.current?.getTracks().forEach((track) => track.stop());
      if (mounted.current) { setState("idle"); setError("Microphone access was unavailable. You can type your symptoms instead."); }
    }
  }

  return <div className="voice-row">
    <button type="button" className="button secondary" onClick={() => state === "recording" ? recorder.current?.stop() : void start()}
      disabled={state === "request" || state === "transcribing"}>{state === "recording" ? <Square size={15} /> : <Mic size={17} />}
      {state === "recording" ? "Stop recording" : state === "transcribing" ? "Transcribing…" : state === "request" ? "Opening microphone…" : "Record symptoms"}</button>
    {error && <Status message={error} />}
  </div>;
}
