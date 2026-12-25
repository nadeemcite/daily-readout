import Day from "@/components/day/Day";
import { backend } from "@/lib/server";
import type { HomePayload } from "@/lib/types";

export default async function Home() {
  return <Day initial={await backend<HomePayload>("/api/home", "/")} />;
}
