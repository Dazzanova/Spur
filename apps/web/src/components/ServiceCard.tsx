import type { ServiceHealth } from '../types/health';

export function ServiceCard({ service }: { service: ServiceHealth }) {
  return (
    <article className="service-card">
      <div className="service-card__topline">
        <span className={`status-dot status-dot--${service.state}`} aria-label={service.state} />
        <span className="service-card__state">{service.state}</span>
      </div>
      <h3>{service.name}</h3>
      <p>{service.description}</p>
      <code>{service.url}</code>
    </article>
  );
}
