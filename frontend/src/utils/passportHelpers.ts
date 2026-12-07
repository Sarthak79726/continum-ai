import type { EmployeePassportData, ForeignKeyReference } from '../types/index.ts';

/**
 * Formats a normalized ForeignKeyReference (or defensive legacy string) for Database tab display.
 */
export function formatForeignKeyReference(fk: ForeignKeyReference | string): string {
  if (typeof fk === 'string') {
    return fk.trim();
  }
  const tableCol =
    fk.target_table && fk.target_column
      ? `${fk.target_table}.${fk.target_column}`
      : fk.target_table || '';
  const targetRef =
    (typeof fk.references === 'string' && fk.references.trim()) ||
    tableCol ||
    (typeof fk.target === 'string' && fk.target.trim()) ||
    '';

  const base =
    fk.column && targetRef
      ? `${fk.column} -> ${targetRef}`
      : fk.column || targetRef;

  if (!base) {
    return '';
  }
  if (typeof fk.on_delete === 'string' && fk.on_delete.trim()) {
    return `${base} (ON DELETE ${fk.on_delete.trim()})`;
  }
  return base;
}

/**
 * Guards async passport state updates so stale responses from superseded or aborted
 * requests for a previous employee never overwrite the currently selected employee.
 */
export function shouldApplyPassportResponse(params: {
  requestId: number;
  currentRequestId: number;
  targetEmployeeId: number;
  selectedEmployeeId: number | null;
}): boolean {
  return (
    params.requestId === params.currentRequestId &&
    params.selectedEmployeeId !== null &&
    params.targetEmployeeId === params.selectedEmployeeId
  );
}

/**
 * Selects only the active employee's passport payload so stale data from another
 * employee is never rendered during rapid selection transitions.
 */
export function getActiveEmployeeFromPassport(
  passportData: EmployeePassportData | null,
  selectedEmployeeId: number | null
) {
  if (!passportData || selectedEmployeeId === null) {
    return undefined;
  }
  return passportData.employee.id === selectedEmployeeId ? passportData.employee : undefined;
}
