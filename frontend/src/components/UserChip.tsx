import type { User } from "@/lib/types";

export default function UserChip({ user: u }: { user: User }) {
  return (
    <a className="mast-user" href="/profile" title="Your profile">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      {u.avatar ? <img src={u.avatar} alt="" width={22} height={22} referrerPolicy="no-referrer" /> : <span aria-hidden="true">🙂</span>}
      <span>{u.name || `@${u.username}`}</span>
    </a>
  );
}
