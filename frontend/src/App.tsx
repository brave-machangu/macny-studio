import { Clapperboard, ShieldCheck, Users } from "lucide-react";
import { lazy, Suspense, type ReactNode } from "react";
import { NavLink, Route, Routes } from "react-router-dom";
import { api } from "./api/client";
import { cx, Loading } from "./components/ui";
import { useAsync } from "./lib/hooks";
import NotFound from "./pages/NotFound";
import Studio from "./pages/Studio";

// The landing page loads eagerly; the rest (React Flow lives in the workspace) load on demand.
const AgentProfile = lazy(() => import("./pages/AgentProfile"));
const CampaignWorkspace = lazy(() => import("./pages/CampaignWorkspace"));
const ScenarioRunPage = lazy(() => import("./pages/ScenarioRunPage"));
const TrustCentre = lazy(() => import("./pages/TrustCentre"));
const Workforce = lazy(() => import("./pages/Workforce"));

function NavItem({ to, icon, children, end }: { to: string; icon: ReactNode; children: ReactNode; end?: boolean }) {
  return (
    <NavLink
      to={to}
      end={end}
      className={({ isActive }) =>
        cx(
          "flex min-h-11 items-center gap-3 rounded-lg px-3 text-lead font-medium transition-colors max-md:min-h-10 max-md:px-2.5 max-md:text-body",
          isActive ? "bg-ink-3 text-white" : "text-stone-400 hover:bg-ink-2 hover:text-stone-100",
        )
      }
    >
      {icon}
      {children}
    </NavLink>
  );
}

function HealthIndicator() {
  const { data, error } = useAsync(() => api.health(), [], { poll: true, intervalMs: 15000 });
  const items: [string, boolean | null][] = data
    ? [
        ["API", data.status === "ok"],
        ["FFmpeg", data.ffmpeg],
        ["Tesseract", data.tesseract],
        ["Ollama", data.ollama === "ok"],
      ]
    : [["API", error ? false : null]];
  return (
    <div className="space-y-1.5 border-t border-ink-3 px-4 py-4 text-meta text-stone-400" aria-label="Local services">
      <p className="mb-1 text-meta font-medium text-stone-300">Local services</p>
      {items.map(([name, ok]) => (
        <div key={name} className="flex items-center justify-between">
          <span>{name}</span>
          <span className={cx("flex items-center gap-1.5", ok ? "text-emerald-400" : ok === false ? "text-red-400" : "text-stone-500")}>
            <span className="size-1.5 rounded-full bg-current" aria-hidden />
            {ok ? "ok" : ok === false ? "down" : "…"}
          </span>
        </div>
      ))}
      {data?.ollama && data.ollama !== "ok" && (
        <p className="pt-1 text-meta text-stone-400">Without Ollama, ATLAS uses its labelled template strategy.</p>
      )}
    </div>
  );
}

export default function App() {
  return (
    <div className="flex h-full min-h-screen">
      <a href="#main" className="sr-only z-50 rounded bg-white px-3 py-2 text-body focus:not-sr-only focus:fixed focus:left-3 focus:top-3">
        Skip to content
      </a>
      <aside className="sticky top-0 flex h-screen w-64 shrink-0 flex-col bg-ink text-stone-200 max-md:hidden">
        <div className="px-5 pb-5 pt-6">
          <p className="text-sub font-semibold tracking-tight text-white">MACNY Studio</p>
          <p className="mt-0.5 text-meta text-stone-400">Verified AI video production</p>
        </div>
        <nav className="flex-1 space-y-1 px-3" aria-label="Workspaces">
          <NavItem to="/" end icon={<Clapperboard className="size-5" aria-hidden />}>
            Campaign Studio
          </NavItem>
          <NavItem to="/agents" icon={<Users className="size-5" aria-hidden />}>
            AI Workforce
          </NavItem>
          <NavItem to="/trust" icon={<ShieldCheck className="size-5" aria-hidden />}>
            Trust Centre
          </NavItem>
        </nav>
        <HealthIndicator />
        <p className="px-5 pb-4 text-meta text-stone-400">Local demo · synthetic businesses only</p>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <nav className="flex gap-1 bg-ink px-3 py-2 md:hidden" aria-label="Workspaces">
          <NavItem to="/" end icon={<Clapperboard className="size-4" aria-hidden />}>Studio</NavItem>
          <NavItem to="/agents" icon={<Users className="size-4" aria-hidden />}>Workforce</NavItem>
          <NavItem to="/trust" icon={<ShieldCheck className="size-4" aria-hidden />}>Trust</NavItem>
        </nav>
        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-[1400px] flex-1 px-4 py-7 outline-none [overflow-anchor:none] md:px-10">
          <Suspense fallback={<Loading />}>
          <Routes>
            <Route path="/" element={<Studio />} />
            <Route path="/campaigns/:id" element={<CampaignWorkspace />} />
            <Route path="/agents" element={<Workforce />} />
            <Route path="/agents/:ref" element={<AgentProfile />} />
            <Route path="/trust" element={<TrustCentre />} />
            <Route path="/trust/runs/:runId" element={<ScenarioRunPage />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
          </Suspense>
        </main>
      </div>
    </div>
  );
}
