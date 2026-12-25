"use client";
// Which day it is depends on where the reader is. The browser's timezone goes to the server in a cookie, nowhere else.
import { useEffect, useState } from "react";
import { useDay } from "./context";

const localDay = () => { const d = new Date(); return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((n) => String(n).padStart(2, "0")).join("-"); };
const known = () => document.cookie.split("; ").find((c) => c.startsWith("tz="))?.slice(3);

export function Clock() {
  const { H } = useDay();
  const [stale, setStale] = useState(false); // the page stayed open past midnight
  useEffect(() => {
    const opened = localDay();
    const sync = () => {
      const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if (!tz || known() === tz) return false;
      document.cookie = `tz=${tz}; path=/; max-age=31536000; samesite=lax${location.protocol === "https:" ? "; secure" : ""}`;
      return known() === tz;
    };
    if (sync() && opened !== H.local) { location.reload(); return; } // first visit, or the reader travelled
    const look = () => { if (!document.hidden) { sync(); setStale(localDay() !== opened); } };
    const t = setInterval(look, 60_000);
    document.addEventListener("visibilitychange", look);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", look); };
  }, [H.local]);
  return stale ? <p className="new-day" role="status">🌅 A new day has started. <a href="/">Open today&apos;s page</a></p> : null;
}
