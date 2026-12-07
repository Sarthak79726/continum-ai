import test from 'node:test';
import assert from 'node:assert/strict';

import {
  formatForeignKeyReference,
  getActiveEmployeeFromPassport,
  isWorkspacePassportMatchingDeparting,
  selectActiveHandover,
  shouldApplyPassportResponse,
} from '../src/utils/passportHelpers.ts';
import type { EmployeeHandoverItem, EmployeePassportData, EmployeeProfile } from '../src/types/index.ts';

const makeEmployee = (id: number, name: string): EmployeeProfile => ({
  id,
  project_id: 1,
  name,
  employee_id_code: `EMP-${id}`,
  role_title: 'Backend Engineer',
  department: 'Engineering',
  responsibilities: [],
  date_joined: '2025-01-01',
  handover_initiation_date: null,
  assigned_successor_id: null,
  handover_status: 'ACTIVE',
  last_activity_date: null,
  contribution_summary: null,
  created_at: '2026-01-01T00:00:00Z',
});

const makePassport = (employee: EmployeeProfile): EmployeePassportData => ({
  employee,
  successor: null,
  timeline: [],
  commits: [],
  pull_requests: [],
  api_endpoints: [],
  schema_records: [],
  bugs_and_debt: [],
  blockers: [],
  knowledge_gaps: [],
  tasks: [],
  decisions: [],
  continuation_plan: [],
});

test('rapid employee switching rejects stale Sarah response when Rahul is selected', () => {
  // User selects Sarah (id=3, requestId=1), then quickly selects Rahul (id=2, requestId=2)
  const sarahId = 3;
  const rahulId = 2;
  const currentRequestId = 2;
  const selectedEmployeeId = rahulId;

  // Sarah's slow response (requestId=1) resolves later
  assert.equal(
    shouldApplyPassportResponse({
      requestId: 1,
      currentRequestId,
      targetEmployeeId: sarahId,
      selectedEmployeeId,
    }),
    false
  );

  // Even a late resolution claiming requestId=2 for Sarah must not apply if Rahul is selected
  assert.equal(
    shouldApplyPassportResponse({
      requestId: 2,
      currentRequestId,
      targetEmployeeId: sarahId,
      selectedEmployeeId,
    }),
    false
  );

  // Rahul's current response applies cleanly
  assert.equal(
    shouldApplyPassportResponse({
      requestId: 2,
      currentRequestId,
      targetEmployeeId: rahulId,
      selectedEmployeeId,
    }),
    true
  );
});

test('getActiveEmployeeFromPassport prevents rendering stale Sarah passport when Rahul is selected', () => {
  const sarahPassport = makePassport(makeEmployee(3, 'Sarah Chen'));
  const rahulPassport = makePassport(makeEmployee(2, 'Rahul Sharma'));

  // Selected employee is Rahul (2), but stale state still holds Sarah (3) -> never display Sarah
  assert.equal(getActiveEmployeeFromPassport(sarahPassport, 2), undefined);

  // Selected employee is null -> never display any passport
  assert.equal(getActiveEmployeeFromPassport(rahulPassport, null), undefined);

  // Matching employee -> returns active profile
  const active = getActiveEmployeeFromPassport(rahulPassport, 2);
  assert.equal(active?.name, 'Rahul Sharma');
});

test('formatForeignKeyReference formats canonical objects, metadata, and legacy strings', () => {
  assert.equal(
    formatForeignKeyReference({
      column: 'user_id',
      target_table: 'users',
      target_column: 'id',
      references: 'users.id',
    }),
    'user_id -> users.id'
  );

  assert.equal(
    formatForeignKeyReference({
      column: 'department_id',
      target_table: 'departments',
      target_column: 'id',
      references: 'departments.id',
      on_delete: 'CASCADE',
    }),
    'department_id -> departments.id (ON DELETE CASCADE)'
  );

  assert.equal(
    formatForeignKeyReference({
      column: null,
      target_table: 'student_profiles',
      target_column: 'id',
      references: 'student_profiles.id',
    }),
    'student_profiles.id'
  );

  assert.equal(formatForeignKeyReference('users.id'), 'users.id');
});

test('selectActiveHandover & isWorkspacePassportMatchingDeparting enforce Suraj -> Sarthak direction', () => {
  const suraj = makeEmployee(11, 'surajsingh4507-del');
  const sarthak = makeEmployee(10, 'Sarthak Gaware');
  const handover: EmployeeHandoverItem = {
    id: 1,
    project_id: 1,
    departing_employee_id: suraj.id,
    successor_employee_id: sarthak.id,
    departing_employee_name: suraj.name,
    successor_employee_name: sarthak.name,
    status: 'HANDOVER_INITIATED',
    commits_count: 15,
    bugs_count: 4,
    knowledge_gaps_count: 1,
  };

  assert.equal(selectActiveHandover([handover])?.departing_employee_id, suraj.id);
  assert.equal(selectActiveHandover([]) , null);

  // Reject Sarthak's passport in incoming workspace when Sarthak is the successor
  assert.equal(
    isWorkspacePassportMatchingDeparting(handover, makePassport(sarthak), [sarthak, suraj]),
    false
  );
  // Accept Suraj's passport when Suraj is departing
  assert.equal(
    isWorkspacePassportMatchingDeparting(handover, makePassport(suraj), [sarthak, suraj]),
    true
  );
});
