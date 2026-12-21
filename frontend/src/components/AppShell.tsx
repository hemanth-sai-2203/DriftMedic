"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, AlertTriangle, GitBranch, LayoutDashboard, Search, ShieldCheck } from "lucide-react";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/incidents", label: "Incidents", icon: AlertTriangle },
  { href: "/investigations", label: "Investigations", icon: Search },
  { href: "/lineage", label: "Lineage", icon: GitBranch },
  { href: "/remediation", label: "Remediation", icon: ShieldCheck },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  return (
    <div className="min-h-screen flex bg-[#090d16] text-slate-200">
      <aside className="w-60 shrink-0 border-r border-slate-800 bg-[#0d1322] flex flex-col">
        <div className="px-5 py-4 border-b border-slate-800 flex items-center gap-2.5">
          <Activity className="w-5 h-5 text-emerald-400" />
          <div>
            <div className="font-semibold tracking-tight text-slate-100">DriftMedic</div>
            <div className="text-[11px] text-slate-400">Incident Workbench</div>
          </div>
        </div>
        <nav className="p-3 space-y-1 flex-1">
          {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
            const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
            return (
              <Link
                key={href}
                href={href}
                className={`flex items-center gap-2.5 px-3 py-2 rounded-md text-sm transition-colors ${
                  active
                    ? "bg-slate-800 text-emerald-300 font-medium"
                    : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-100"
                }`}
              >
                <Icon className="w-4 h-4" />
                {label}
              </Link>
            );
          })}
        </nav>
        <div className="p-4 border-t border-slate-800 text-[11px] text-slate-500 space-y-1">
          <div>Env: <span className="text-amber-300">offline / dev</span></div>
          <div>Live remediation: <span className="text-slate-300">disabled</span></div>
        </div>
      </aside>
      <main className="flex-1 min-w-0 p-6 md:p-8">{children}</main>
    </div>
  );
}
