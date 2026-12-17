import { backend } from "@/lib/server";
import type { MePayload } from "@/lib/types";
import ProfileForm from "./ProfileForm";

export const metadata = { title: "Roz ka Akhbaar · Your profile" };

export default async function Profile() {
  const me = await backend<MePayload>("/api/me", "/profile");
  return <ProfileForm me={me} />;
}
