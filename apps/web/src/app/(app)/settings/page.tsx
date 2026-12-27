import { apiGet } from "@/lib/api";
import { getActive } from "@/lib/me";
import type { AuthSession, DeviceKey } from "@/lib/types";
import { TableSkeleton } from "@/components/ui";
import { PasswordForm } from "@/components/settings/password-form";
import { SessionsList } from "@/components/settings/sessions-list";
import { SignInOptions } from "@/components/settings/sign-in-options";
import { Panel, RoleBadge, formatWhen } from "@/components/settings/ui";
import { Soon } from "@/components/soon";

export const dynamic = "force-dynamic";

async function Sessions() {
  const { items } = await apiGet<{ items: AuthSession[] }>("/api/v1/auth/sessions");
  return <SessionsList sessions={items} />;
}

async function Options() {
  const [sessions, keys] = await Promise.all([
    apiGet<{ items: AuthSession[] }>("/api/v1/auth/sessions"),
    apiGet<{ items: DeviceKey[] }>("/api/v1/auth/device-keys"),
  ]);
  return <SignInOptions session={sessions.items.find((s) => s.current) ?? null} keys={keys.items} />;
}

export default async function SettingsPage() {
  const { me, membership } = await getActive();
  const rows: [string, React.ReactNode][] = [
    ["Name", me.user.name],
    ["Email", <span key="e" className="font-mono">{me.user.email}</span>],
    ["Account created (UTC)", <span key="c" className="font-mono">{formatWhen(me.user.created_at)}</span>],
    ["Last sign-in (UTC)", <span key="l" className="font-mono">{formatWhen(me.user.last_login_at)}</span>],
    [
      "Active project",
      membership ? (
        <span key="p" className="inline-flex items-center gap-2">
          {membership.project.name} <RoleBadge role={membership.role} />
        </span>
      ) : (
        "—"
      ),
    ],
  ];
  return (
    <>
      <Panel title="Profile" id="profile">
        <dl className="grid max-w-xl grid-cols-[10rem_1fr] gap-y-1.5">
          {rows.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-zinc-500">{k}</dt>
              <dd className="text-zinc-200">{v}</dd>
            </div>
          ))}
        </dl>
      </Panel>
      <Panel title="Sign-in on this device" id="sign-in" description="Two ways not to type your password every time. Your password always works.">
        <Soon fallback={<TableSkeleton rows={2} />} work={Options()} />
      </Panel>
      <Panel title="Password" id="password">
        <PasswordForm />
      </Panel>
      <Panel title="Active sessions" id="sessions" description="Revoke a session to sign that device out.">
        <Soon fallback={<TableSkeleton rows={3} />} work={Sessions()} />
      </Panel>
    </>
  );
}
