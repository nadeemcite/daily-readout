"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { LangPick } from "@/components/day/Top";
import type { Lang, MePayload } from "@/lib/types";

const LABEL: Record<string, string> = { read: "🎙️ Read-aloud recordings", grade: "✏️ Graded answers", speak: "🔊 Extra audio clips" };

export default function ProfileForm({ me: initial }: { me: MePayload }) {
  const [me, setMe] = useState(initial);
  const [name, setName] = useState(initial.user.name || "");
  const [username, setUsername] = useState(initial.user.username || "");
  const [msg, setMsg] = useState<{ t: string; err?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const u = me.user;
  const dirty = name.trim() !== (u.name || "") || username.trim().toLowerCase() !== (u.username || "");

  const [choice, setChoice] = useState<{ t: string; err?: boolean } | null>(null);
  const scoring = me.categories.filter((c) => c.on && c.scored);
  async function change(body: { help_lang: Lang } | { categories: string[] }, done: string) {
    setBusy(true); setChoice(null);
    try {
      setMe(await api<MePayload>("/api/me", body, "PATCH"));
      setChoice({ t: `✅ ${done}` });
    } catch (e) { setChoice({ t: `😕 ${(e as Error).message}`, err: true }); }
    finally { setBusy(false); }
  }
  const flip = (key: string) =>
    void change({ categories: me.categories.filter((c) => (c.key === key ? !c.on : c.on)).map((c) => c.key) }, "Saved!");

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
        <div className="mast-strip"><a href="/">← Today</a><a href="/auth/logout">Sign out</a></div>
        <div className="mast-main"><div className="mast-title">
          <h1><span className="t1">Daily</span> <span className="t3">Reader</span></h1>
          <p className="mast-sub">Your profile</p>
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
        <section className="card c-revise span-5">
          <span className="label">💬 Help language</span>
          <p>Short help notes next to the English come in this language.</p>
          <LangPick value={u.help_lang} busy={busy} onPick={(l) => void change({ help_lang: l },
            l === "none" ? "Saved!" : "Saved! Today's notes may take a minute or two to appear.")} />
          <h3 className="cats-title">What you read every day</h3>
          <ul className="cats">
            {me.categories.map((c) => {
              const last = c.on && c.scored && scoring.length === 1; // one that scores must stay on
              return (
                <li key={c.key}><label>
                  <input type="checkbox" checked={c.on} disabled={busy || last} onChange={() => flip(c.key)} />
                  <span><b>{c.name}</b><small>{last ? "At least one with a score stays on" : c.scored ? "10 points a day" : "Just for fun, no score"}</small></span>
                </label></li>
              );
            })}
          </ul>
          {choice ? <p className={`profile-msg${choice.err ? " err" : ""}`} role="status">{choice.t}</p> : null}
        </section>
        <section className="card c-tech span-12">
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
