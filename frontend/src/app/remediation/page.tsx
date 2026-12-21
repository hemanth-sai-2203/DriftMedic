export default function RemediationPage() {
  return (
    <div className="space-y-5 max-w-4xl">
      <div>
        <h1 className="text-2xl font-semibold text-slate-100">Branch-Verified Remediation</h1>
        <p className="text-sm text-slate-400">
          Controlled Phase 17 workflow: Proposal → Validation → Isolated Neon Branch Verification →
          Human Approval → Draft GitHub PR.
        </p>
      </div>

      <div className="p-4 rounded-lg border border-amber-800 bg-amber-950/30 text-amber-200 text-sm space-y-1">
        <div className="font-medium">Live External Operations Disabled</div>
        <p className="text-xs text-amber-300/80">
          <code>BRANCH_VERIFICATION_LIVE_ENABLED</code> and <code>GITHUB_PR_LIVE_ENABLED</code> default
          to <code>False</code>. No live Neon branches, database writes, or GitHub PR mutations are
          permitted without explicit operator enablement and OIDC approval.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-sm">
        <div className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-1.5">
          <div className="font-medium text-slate-100">Safety Gates Enforced</div>
          <ul className="text-xs text-slate-400 list-disc pl-4 space-y-1">
            <li>Allowlisted dbt SQL paths &amp; SQLGlot parsing</li>
            <li>Destructive SQL &amp; upstream fault-masking rejection</li>
            <li>Explicit human approval bound to SHA-256 patch hash</li>
            <li>Authenticated Separation of Duties (SoD)</li>
          </ul>
        </div>
        <div className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-1.5">
          <div className="font-medium text-slate-100">Lifecycle Progression</div>
          <div className="text-xs font-mono text-slate-300 leading-relaxed">
            PROPOSED → VALIDATED → BRANCH_VERIFICATION_RUNNING → VERIFIED → AWAITING_APPROVAL → APPROVED → PR_CREATED
          </div>
        </div>
      </div>
    </div>
  );
}
