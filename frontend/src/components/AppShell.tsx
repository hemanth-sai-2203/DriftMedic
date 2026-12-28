"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  FlaskConical,
  GitBranch,
  LayoutDashboard,
  Menu,
  Search,
  ShieldCheck,
  X,
} from "lucide-react";
import { ApiError, driftmedicApi } from "@/lib/api";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/lab", label: "Interactive Lab", icon: FlaskConical },
  { href: "/incidents", label: "Incidents", icon: AlertTriangle },
  { href: "/investigations", label: "Investigations", icon: Search },
  { href: "/lineage", label: "Lineage", icon: GitBranch },
  { href: "/remediation", label: "Remediation", icon: ShieldCheck },
  { href: "/evaluation", label: "Evaluation", icon: BarChart3 },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [modeLabel, setModeLabel] = useState<string>("checking backend...");
  const [modeTone, setModeTone] = useState<string>("text-slate-400");

  useEffect(() => {
    const ac = new AbortController();
    let cancelled = false;

    async function probeBackend() {
      try {
        await driftmedicApi.checkHealthLive(ac.signal);
      } catch {
        if (!cancelled) {
          setModeLabel("backend unreachable");
          setModeTone("text-red-300");
        }
        return;
      }

      if (cancelled) return;

      let summaryOk = false;
      let publicDemo = false;
      try {
        const s = await driftmedicApi.getDashboardSummary();
        summaryOk = true;
        publicDemo = Boolean(s.public_demo_mode);
      } catch {
        summaryOk = false;
      }

      if (cancelled) return;

      if (!summaryOk) {
        setModeLabel("backend online · DB unavailable");
        setModeTone("text-amber-300");
        return;
      }

      if (!publicDemo) {
        setModeLabel("backend online · writable");
        setModeTone("text-emerald-300");
        return;
      }

      try {
        await driftmedicApi.listDemoScenarios(ac.signal);
        if (!cancelled) {
          setModeLabel("public demo · Lab enabled");
          setModeTone("text-sky-300");
        }
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 403) {
          setModeLabel("public demo · Lab disabled");
          setModeTone("text-amber-300");
        } else {
          setModeLabel("public demo (read-only)");
          setModeTone("text-sky-300");
        }
      }
    }

    void probeBackend();
    return () => {
      cancelled = true;
      ac.abort();
    };
  }, []);

  const navContent = (
    <>
      <nav className="p-3 space-y-1 flex-1" aria-label="Primary navigation">
        {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
          const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
          return (
            <Link
              key={href}
              href={href}
              onClick={() => setMobileOpen(false)}
              className={`flex items-center gap-2.5 px-3 py-2 rounded-md text-sm transition-colors ${
                active
                  ? "bg-slate-800 text-emerald-300 font-medium"
                  : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-100"
              }`}
            >
              <Icon className="w-4 h-4 shrink-0" />
              {label}
            </Link>
          );
        })}
      </nav>
      <div className="p-4 border-t border-slate-800 text-[11px] text-slate-500 space-y-1">
        <div>
          Mode: <span className={modeTone}>{modeLabel}</span>
        </div>
        <div>
          Live remediation: <span className="text-slate-300">disabled</span>
        </div>
      </div>
    </>
  );

  return (
    <div className="min-h-screen flex flex-col md:flex-row bg-[#090d16] text-slate-200">
      <header className="md:hidden px-4 py-3 border-b border-slate-800 bg-[#0d1322] flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Activity className="w-5 h-5 text-emerald-400" />
          <span className="font-semibold text-slate-100">DriftMedic</span>
        </div>
        <button
          type="button"
          aria-label="Toggle navigation"
          onClick={() => setMobileOpen((prev) => !prev)}
          className="p-1.5 rounded border border-slate-700 text-slate-300"
        >
          {mobileOpen ? <X className="w-4 h-4" /> : <Menu className="w-4 h-4" />}
        </button>
      </header>
      {mobileOpen && (
        <div className="md:hidden border-b border-slate-800 bg-[#0d1322] flex flex-col">
          {navContent}
        </div>
      )}

      <aside className="hidden md:flex w-60 shrink-0 border-r border-slate-800 bg-[#0d1322] flex-col">
        <div className="px-5 py-4 border-b border-slate-800 flex items-center gap-2.5">
          <Activity className="w-5 h-5 text-emerald-400" />
          <div>
            <div className="font-semibold tracking-tight text-slate-100">DriftMedic</div>
            <div className="text-[11px] text-slate-400">Incident Workbench</div>
          </div>
        </div>
        {navContent}
      </aside>
      <main className="flex-1 min-w-0 p-4 sm:p-6 md:p-8">{children}</main>
    </div>
  );
}
