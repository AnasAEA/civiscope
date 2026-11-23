import { PublicDossier } from "../../../components/publication";
import { Unavailable } from "../../../components/states";
import { findCase } from "../../../lib/pages";

export const dynamic = "force-dynamic";

type Props = { params: Promise<{ slug: string }> };

export async function generateMetadata({ params }: Props) {
  const { slug } = await params;
  const found = await findCase(slug);
  return { title: found?.investigation.title ?? "Publications unavailable" };
}

export default async function CasePage({ params }: Props) {
  const { slug } = await params;
  const found = await findCase(slug);
  return found ? <PublicDossier {...found} /> : <Unavailable />;
}
