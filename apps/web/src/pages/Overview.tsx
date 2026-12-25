import { ServiceCard } from '../components/ServiceCard';
import { IncidentInvestigation } from '../components/IncidentInvestigation';
import { useServiceHealth } from '../hooks/useServiceHealth';

const navigation = ['Incidents', 'Investigations', 'Services', 'History', 'Settings'];

export function Overview() {
  const { services, updatedAt, refresh } = useServiceHealth();

  const healthyCount = services.filter((service) => service.state === 'healthy').length;

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="/" aria-label="Spur home"><span className="brand-mark">S</span><span>spur</span></a>
        <p className="sidebar-label">WORKSPACE</p>
        <nav aria-label="Main navigation">
          {navigation.map((item, index) => (
            <a className={`nav-link${index === 0 ? ' nav-link--active' : ''}`} href={index === 0 ? '#incidents' : '#'} key={item}>
              <span className="nav-icon">{['◈', '⌁', '⌘', '◷', '⚙'][index]}</span>{item}
              {index > 0 && <span className="nav-soon">Soon</span>}
            </a>
          ))}
        </nav>
        <div className="sidebar-footer"><span className="status-dot status-dot--healthy" />Local environment</div>
      </aside>
      <main className="main-content">
        <header className="topbar"><span>Workspace <span className="breadcrumb">/ Overview</span></span><span className="environment-pill">DEVELOPMENT</span></header>
        <section className="page-heading">
          <div><p className="eyebrow">SYSTEM STATUS</p><h1>Good morning, operator.</h1><p className="subtitle">A clear view of your services and observability stack.</p></div>
          <button className="refresh-button" onClick={() => void refresh()}>↻ <span>Refresh</span></button>
        </section>
        <section className="summary-row" aria-label="System summary">
          <div className="summary-card"><span className="summary-label">SERVICES ONLINE</span><strong>{services.length ? `${healthyCount} / ${services.length}` : '—'}</strong><span className="summary-note">Simulator and API</span></div>
          <div className="summary-card"><span className="summary-label">ACTIVE INCIDENTS</span><strong>—</strong><span className="summary-note">Incident workspace below</span></div>
          <div className="summary-card"><span className="summary-label">LAST HEALTH CHECK</span><strong className="summary-time">{updatedAt ?? 'Checking…'}</strong><span className="summary-note">Auto-refresh every 15 seconds</span></div>
        </section>
        <section className="section-heading"><div><p className="eyebrow">RUNTIME</p><h2>Service health</h2></div><span className="section-meta">{healthyCount} healthy</span></section>
        <div className="service-grid">{services.map((service) => <ServiceCard key={service.name} service={service} />)}</div>
        <IncidentInvestigation />
        <section className="stack-banner"><div className="stack-symbol">⌁</div><div><strong>Observability stack</strong><p>Prometheus, Loki and Tempo are available through Grafana.</p></div><a href={import.meta.env.VITE_GRAFANA_URL ?? 'http://localhost:3000'} target="_blank" rel="noreferrer">Open Grafana <span>↗</span></a></section>
        <footer>SPUR <span>·</span> Intelligent Production Incident Investigation</footer>
      </main>
    </div>
  );
}
