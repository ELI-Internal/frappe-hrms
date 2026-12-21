import frappe
from frappe import _
from frappe.utils import add_days, get_fullname, getdate

from hrms.hr.doctype.shift_assignment.shift_assignment import has_overlapping_timings
from hrms.hr.doctype.shift_assignment_tool.shift_assignment_tool import create_shift_assignment


def get_current_assignments(from_date, **filters) -> list[dict]:
	"""Submitted, active assignments that apply on or after `from_date`"""
	return frappe.get_list(
		"Shift Assignment",
		filters={"docstatus": 1, "status": "Active", **filters},
		or_filters=[["end_date", ">=", from_date], ["end_date", "is", "not set"]],
		fields=[
			"name",
			"employee",
			"shift_type",
			"start_date",
			"end_date",
			"owner",
			"shift_schedule_assignment",
		],
		order_by="start_date",
		limit_page_length=0,
	)


@frappe.whitelist()
def get_shifts() -> list[dict]:
	frappe.has_permission("Shift Assignment", "create", throw=True)

	employees = {}
	for row in get_current_assignments(getdate()):
		employees.setdefault(row.shift_type, set()).add(row.employee)

	shifts = frappe.get_list(
		"Shift Type", fields=["name", "start_time", "end_time"], order_by="name", limit_page_length=0
	)
	for shift in shifts:
		shift.employee_count = len(employees.get(shift.name, []))

	return shifts


@frappe.whitelist()
def get_shift_employees(shift_type: str) -> dict:
	"""One entry per employee, however many assignment records they have for the shift"""
	frappe.has_permission("Shift Assignment", "create", throw=True)

	employees = frappe.get_list(
		"Employee",
		filters={"status": "Active"},
		fields=["name", "employee_name", "department"],
		order_by="employee_name",
		limit_page_length=0,
	)

	records, other_shifts = {}, {}
	for row in get_current_assignments(getdate()):
		if row.shift_type == shift_type:
			records.setdefault(row.employee, []).append(row)
		else:
			other_shifts.setdefault(row.employee, {})[row.shift_type] = True

	assigned, unassigned = [], []
	for employee in employees:
		rows = records.get(employee.name)
		if not rows:
			employee.current_shift = ", ".join(other_shifts.get(employee.name, []))
			unassigned.append(employee)
			continue

		ends = [row.end_date for row in rows]
		weekly = any(row.shift_schedule_assignment for row in rows)
		employee.update(
			{
				"since": rows[0].start_date,
				"until": None if None in ends else max(ends),
				"assigned_by": get_fullname(rows[0].owner),
				"weekly": weekly,
			}
		)
		assigned.append(employee)

	return {"assigned": assigned, "unassigned": unassigned}


@frappe.whitelist(methods=["POST"])
def update_shift_employees(
	shift_type: str, add: str | list | None = None, remove: str | list | None = None
) -> None:
	"""
	`add`: give these employees the shift from today with no end date, ending any clashing shift.
	`remove`: stop the shift for these employees from today.
	"""
	frappe.has_permission("Shift Assignment", "create", throw=True)
	from_date = getdate()

	for employee in frappe.parse_json(remove) or []:
		stop_weekly_schedules(employee, shift_type)
		for row in get_current_assignments(from_date, employee=employee, shift_type=shift_type):
			end_assignment(row, from_date)

	for employee in frappe.parse_json(add) or []:
		stop_weekly_schedules(employee, shift_type)
		for row in get_current_assignments(from_date, employee=employee):
			if row.shift_type == shift_type or has_overlapping_timings(shift_type, row.shift_type):
				stop_weekly_schedules(employee, row.shift_type)
				end_assignment(row, from_date)

		company = frappe.db.get_value("Employee", employee, "company")
		create_shift_assignment(employee, company, shift_type, from_date, None, "Active")


def stop_weekly_schedules(employee: str, shift_type: str) -> None:
	"""Stops the background job from creating new weekly records for this shift"""
	schedules = frappe.get_all("Shift Schedule", filters={"shift_type": shift_type}, pluck="name")
	if not schedules:
		return

	for name in frappe.get_all(
		"Shift Schedule Assignment",
		filters={"employee": employee, "shift_schedule": ["in", schedules], "enabled": 1},
		pluck="name",
	):
		doc = frappe.get_doc("Shift Schedule Assignment", name)
		doc.enabled = 0
		doc.save()


def end_assignment(row: dict, from_date) -> None:
	doc = frappe.get_doc("Shift Assignment", row.name)
	if getdate(doc.start_date) < from_date:
		doc.end_date = add_days(from_date, -1)
		doc.save()
		return

	# starts on or after the change date: nothing to keep
	if frappe.db.exists(
		"Attendance",
		{"employee": doc.employee, "shift": doc.shift_type, "attendance_date": [">=", doc.start_date]},
	):
		frappe.throw(
			_("{0} already has attendance for this shift today. Please make this change tomorrow.").format(
				frappe.bold(doc.employee_name)
			)
		)
	doc.cancel()
