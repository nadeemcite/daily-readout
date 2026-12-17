import type { MePayload } from "@/lib/types";

export default function UserChip({ me }: { me: MePayload | null }) {
  const u = me?.user;
  if (!u) return null;
  return (
    <a className="mast-user" href="/profile" title="Your profile">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      {u.avatar ? <img src={u.avatar} alt="" width={22} height={22} referrerPolicy="no-referrer" /> : <span aria-hidden="true">🙂</span>}
      <span>@{u.username}</span>
    </a>
  );
}
