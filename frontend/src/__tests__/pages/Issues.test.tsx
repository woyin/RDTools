/** JR-M06: /issues redirects to the work-item pool with the Bug filter. */

import { render, screen } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useSearchParams } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import Issues from '../../pages/Issues';

function WorkItemsProbe() {
  const [searchParams] = useSearchParams();
  return <div>work-items page: type={searchParams.get('type')}</div>;
}

describe('Issues (JR-M06 redirect)', () => {
  it('lands on the work items list filtered to bug-type defects', () => {
    render(
      <MemoryRouter initialEntries={['/issues']}>
        <Routes>
          <Route path="/issues" element={<Issues />} />
          <Route path="/work-items" element={<WorkItemsProbe />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(screen.getByText('work-items page: type=bug')).toBeInTheDocument();
  });
});
