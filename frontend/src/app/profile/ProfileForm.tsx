"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import type { MePayload } from "@/lib/types";

const LABEL: Record<string, string> = { read: "🎙️ Read-aloud recordings", grade: "✏️ Graded answers", speak: "🔊 Extra audio clips" };

export default function ProfileForm({ me: initial }: { me: MePayload }) {
  const [me, setMe] = useState(initial);
  const [name, setName] = useState(initial.user.name || "");
  const [username, setUsername] = useState(initial.user.username || "");
  const [msg, setMsg] = useState<{ t: string; err?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const u = me.user;
  const dirty = name.trim() !== (u.name || "") || username.trim().toLowerCase() !== (u.username || "");

  async function save(ev: React.FormEvent) {
    ev.preventDefault();
    setBusy(true); setMsg(null);
    try {
      const r = await api<MePayload>("/api/me", { name: name.trim(), username: username.trim().toLowerCase() }, "PATCH");
      setMe(r); setName(r.user.name || ""); setUsername(r.user.username || "");
      setMsg({ t: "✅ Saved!" });
    } catch (e) { setMsg({ t: `😕 ${(e as Error).message}`, err: true }); }
    finally { setBusy(false); }
  }

  return (
    <div className="profile-page">
      <header className="masthead">
        <div className="mast-strip"><a href="/">← All editions</a><a href="/auth/logout">Sign out</a></div>
        <div className="mast-main"><div className="mast-title">
          <h1><span className="t1">Roz</span> <span className="t2">ka</span> <span className="t3">Akhbaar</span></h1>
          <p className="mast-sub">The Daily Readout · your profile</p>
        </div></div>
      </header>
      <main className="paper profile">
        <section className="card c-word span-7">
          <span className="label">🙂 Your profile</span>
          <div className="profile-head">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            {u.avatar ? <img className="avatar" src={u.avatar} alt="" width={72} height={72} referrerPolicy="no-referrer" /> : <span className="avatar" aria-hidden="true">🙂</span>}
            <div><h2>{u.name || u.username}</h2><p className="small">@{u.username}{u.is_owner ? " · editor" : ""}</p></div>
          </div>
          <form className="profile-form" onSubmit={save}>
            <label htmlFor="p-name">Display name</label>
            <input id="p-name" value={name} maxLength={40} required onChange={(e) => setName(e.target.value)} />
            <label htmlFor="p-user">Username</label>
            <div className="at-input"><span>@</span>
              <input id="p-user" value={username} minLength={3} maxLength={20} pattern="[a-zA-Z0-9_]{3,20}" required
                autoCapitalize="off" autoComplete="off" spellCheck={false} onChange={(e) => setUsername(e.target.value)} />
            </div>
            <p className="small">3–20 letters, numbers or _. Usernames are unique.</p>
            <label htmlFor="p-email">Email</label>
            <input id="p-email" value={u.email} readOnly disabled />
            <div className="row">
              <button className="btn btn-primary" type="submit" disabled={busy || !dirty}>{busy ? "Saving…" : "Save"}</button>
              {msg ? <span className={`profile-msg${msg.err ? " err" : ""}`} role="status">{msg.t}</span> : null}
            </div>
          </form>
        </section>
        <section className="card c-tech span-5">
          <span className="label">📊 Today&apos;s usage</span>
          {Object.keys(me.caps).length ? (
            <ul className="usage">
              {Object.entries(me.caps).map(([k, cap]) => (
                <li key={k}><span>{LABEL[k] || k}</span><b>{me.usage[k] || 0} / {cap}</b></li>
              ))}
            </ul>
          ) : <p>No daily limits on this account.</p>}
          <p className="small">Limits reset every day. Your answers, scores and streak are private to you.</p>
        </section>
      </main>
    </div>
  );
}
