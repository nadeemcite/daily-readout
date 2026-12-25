import type { Metadata } from "next";
import Day from "@/components/day/Day";
import { backend } from "@/lib/server";
import type { HomePayload } from "@/lib/types";

type Props = { params: Promise<{ date: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  return { title: `Daily Reader · ${(await params).date}` };
}

export default async function OlderDay({ params }: Props) {
  const { date } = await params;
  return <Day initial={await backend<HomePayload>(`/api/home?day=${encodeURIComponent(date)}`, `/d/${date}`)} />;
}
