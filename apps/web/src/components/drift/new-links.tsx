"use client";

import Link from "next/link";
import { useCan } from "@/components/auth/role-context";
import { primaryBtn, secondaryBtn } from "@/components/evals/ui";

/** Members only, as in the API. */
export function NewReportLink() {
  if (!useCan("member")) return null;
  return (
    <Link href="/drift/new" className={`${primaryBtn} inline-block leading-[1.625rem]`}>
      New report
    </Link>
  );
}

/** Admins only, as in the API. */
export function NewMonitorLink() {
  if (!useCan("admin")) return null;
  return (
    <Link href="/drift/monitors/new" className={`${secondaryBtn} inline-block leading-[1.625rem]`}>
      New monitor
    </Link>
  );
}
