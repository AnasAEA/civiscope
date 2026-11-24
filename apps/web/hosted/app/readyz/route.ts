import { getCatalog } from "../../lib/catalog";

export const dynamic = "force-dynamic";

export async function GET() {
  const ready = (await getCatalog()) !== null;
  return Response.json({ status: ready ? "ok" : "unavailable" }, { status: ready ? 200 : 503 });
}
