import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Overview } from './Overview';

vi.mock('../services/health', () => ({ getServiceHealth: vi.fn().mockResolvedValue([]) }));

describe('Overview', () => {
  it('renders Spur branding and future navigation', () => {
    render(<Overview />);
    expect(screen.getByRole('link', { name: 'Spur home' })).toBeInTheDocument();
    expect(screen.getByText('Investigations')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Service health' })).toBeInTheDocument();
  });
});
