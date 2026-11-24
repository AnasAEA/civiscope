import { notFound } from "next/navigation";
import { getCatalog } from "./catalog";

export async function findCase(slug: string, number?: string) {
  const catalog = await getCatalog();
  if (!catalog) return null;
  const investigation = catalog.investigations.find((item) => item.slug === slug);
  if (!investigation) notFound();

  const index = number === undefined ? investigation.versions.length - 1 :
    investigation.versions.findIndex((entry) => String(entry.number) === number);
  if (index < 0) notFound();
  return { investigation, version: investigation.versions[index], previous: investigation.versions[index - 1] };
}
