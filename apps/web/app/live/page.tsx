import { LivePublicWeb } from "@/components/live-public-web";

export const metadata = {
  title: "Live public-web investigation | Civiscope",
  description:
    "Isolated public-web link collection and offline dossier analysis via the loopback demo runner.",
};

export default function LivePage() {
  return (
    <main id="main" tabIndex={-1}>
      <LivePublicWeb />
    </main>
  );
}
