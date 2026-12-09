import { lazy, Suspense } from "react";
import { BrowserRouter, Route, Routes, useLocation } from "react-router-dom";
import { ErrorBoundary, Shell } from "./components/Shell";
import { Loading, ToastProvider } from "./components/ui";

const HowItWorks = lazy(() => import("./pages/HowItWorks"));
const Readiness = lazy(() => import("./pages/Readiness"));
const Submit = lazy(() => import("./pages/Submit"));
const Exceptions = lazy(() => import("./pages/Exceptions"));
const Mappings = lazy(() => import("./pages/Mappings"));
const Kpis = lazy(() => import("./pages/Kpis"));
const DemandFinancial = lazy(() => import("./pages/DemandFinancial"));
const PlanEvolution = lazy(() => import("./pages/PlanEvolution"));
const BaseNpi = lazy(() => import("./pages/BaseNpi"));
const Dq = lazy(() => import("./pages/Dq"));
const Monitoring = lazy(() => import("./pages/Monitoring"));
const Notifications = lazy(() => import("./pages/Notifications"));
const DataModel = lazy(() => import("./pages/DataModel"));
const Admin = lazy(() => import("./pages/Admin"));

function Routed() {
  const loc = useLocation();
  return (
    <ErrorBoundary resetKey={loc.pathname}>
      <Suspense fallback={<Loading label="Loading page" />}>
        <Routes>
          <Route path="/" element={<Readiness />} />
          <Route path="/how-it-works" element={<HowItWorks />} />
          <Route path="/submit" element={<Submit />} />
          <Route path="/exceptions" element={<Exceptions />} />
          <Route path="/mappings" element={<Mappings />} />
          <Route path="/kpis" element={<Kpis />} />
          <Route path="/demand-financial" element={<DemandFinancial />} />
          <Route path="/plan-evolution" element={<PlanEvolution />} />
          <Route path="/base-npi" element={<BaseNpi />} />
          <Route path="/dq" element={<Dq />} />
          <Route path="/monitoring" element={<Monitoring />} />
          <Route path="/notifications" element={<Notifications />} />
          <Route path="/data-model" element={<DataModel />} />
          <Route path="/admin" element={<Admin />} />
          <Route path="*" element={<Readiness />} />
        </Routes>
      </Suspense>
    </ErrorBoundary>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <ToastProvider>
        <Shell><Routed /></Shell>
      </ToastProvider>
    </BrowserRouter>
  );
}
