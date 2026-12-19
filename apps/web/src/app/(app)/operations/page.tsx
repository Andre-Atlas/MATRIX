// W1 (Ciclo 7, AND-98): health of the server, job queue and worker slots, last backup and error counts, read on
// the Next server from the API's /ready and the /metrics of the API and the worker. Admins of the active project
// only: the numbers cover every project on this server (no project, key or model ever appears in them).
import { getActive } from "@/lib/me";
import { readOperations } from "@/lib/operations-fetch";
import { summarize } from "@/lib/operations";
import { roleAtLeast } from "@/lib/types";
import { OperationsView } from "@/components/operations/operations-view";
import { Forbidden } from "@/components/settings/ui";

export const dynamic = "force-dynamic";

export default async function OperationsPage() {
  const { projectId, role } = await getActive();
  if (!projectId || !roleAtLeast(role, "admin")) return <Forbidden min="admin" what="the server's operations" />;
  return <OperationsView s={summarize(await readOperations())} />;
}
