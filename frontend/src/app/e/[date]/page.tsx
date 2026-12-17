import type { Metadata } from "next";
import Edition from "@/components/edition/Edition";
import { backend } from "@/lib/server";
import type { EditionPayload, MePayload } from "@/lib/types";

type Props = { params: Promise<{ date: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { date } = await params;
  return { title: `Roz ka Akhbaar · ${date}` };
}

export default async function EditionPage({ params }: Props) {
  const { date } = await params;
  const next = `/e/${date}`;
  const [payload, me] = await Promise.all([
    backend<EditionPayload>(`/api/editions/${encodeURIComponent(date)}`, next),
    backend<MePayload>("/api/me", next),
  ]);
  return <Edition payload={payload} me={me} />;
}
