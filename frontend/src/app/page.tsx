import { backend } from "@/lib/server";
import type { EditionListItem, MePayload } from "@/lib/types";
import UserChip from "@/components/UserChip";

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const short = (iso: string) => {
  const d = new Date(`${iso}T12:00:00Z`);
  return `${DAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
};

export const metadata = { title: "Roz ka Akhbaar · All editions" };

export default async function Archive() {
  const [list, me] = await Promise.all([
    backend<{ editions: EditionListItem[] }>("/api/editions", "/"),
    backend<MePayload>("/api/me", "/"),
  ]);
  const tones = ["c-word", "c-tech", "c-read", "c-flash"];
  return (
    <div className="archive">
      <header className="masthead">
        <div className="mast-strip"><span>All editions</span><UserChip me={me} /></div>
        <div className="mast-main"><div className="mast-title">
          <h1><span className="t1">Roz</span> <span className="t2">ka</span> <span className="t3">Akhbaar</span></h1>
          <p className="mast-sub">The Daily Readout · all editions</p>
        </div></div>
      </header>
      <main className="paper archive-list">
        {list.editions.map((e, i) => (
          <a key={e.date} className={`card archive-card ${e.sunday ? "c-sunday" : tones[i % 4]}`} href={`/e/${e.date}`}>
            <span className="label">No. {e.no}{e.sunday ? " · 🌞 Sunday" : ""}</span>
            <h2>{short(e.date)}</h2>
            <p>🔤 <b>{e.word}</b>{e.term ? <> · 🤖 {e.term}</> : null}</p>
            <p className="small">{e.headline}</p>
          </a>
        ))}
        {list.editions.length ? null : <p className="card">No editions yet. The first one arrives tonight.</p>}
      </main>
    </div>
  );
}
