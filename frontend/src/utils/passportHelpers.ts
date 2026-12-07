import type {
  EmployeeHandoverItem,
  EmployeePassportData,
  EmployeeProfile,
  ForeignKeyReference,
} from '../types/index.ts';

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

/**
 * Resolves the active handover direction (departing -> successor) strictly from explicit
 * handover records, NEVER falling back to arbitrary profiles with EVIDENCE_REVIEW status.
 */
export function selectActiveHandover(
  handovers: EmployeeHandoverItem[],
  requestedHandoverId?: number | null
): EmployeeHandoverItem | null {
  if (!handovers || handovers.length === 0) {
    return null;
  }
  if (requestedHandoverId != null) {
    const matched = handovers.find((h) => h.id === requestedHandoverId);
    if (matched) {
      return matched;
    }
  }
  return handovers[0];
}

/**
 * Validates that an incoming workspace passport actually belongs to the departing employee
 * rather than the successor (even if the successor also has repository commits).
 */
export function isWorkspacePassportMatchingDeparting(
  handover: EmployeeHandoverItem | null,
  passportData: EmployeePassportData | null,
  employees?: EmployeeProfile[]
): boolean {
  if (!handover || !passportData) {
    return false;
  }
  if (passportData.employee.id !== handover.departing_employee_id) {
    return false;
  }
  if (
    handover.successor_employee_id !== null &&
    passportData.employee.id === handover.successor_employee_id
  ) {
    return false;
  }
  if (employees && employees.length > 0) {
    const depExists = employees.some((e) => e.id === handover.departing_employee_id);
    if (!depExists) return false;
  }
  return true;
}
